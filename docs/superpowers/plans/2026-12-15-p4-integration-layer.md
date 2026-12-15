<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P4 Integration Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a person find items in every connected app, recognise the right one (picture, facts) before printing, scan a Snipe-IT location code into a printable asset list, and print Kept labels and Paperless ASN labels, all read-only towards the apps.

**Architecture:** One capability table (`integrations/capabilities.py`) becomes the single source of the app lists; plugins gain optional `search` facts, `details`, `image` and `recognises`. An aggregating route fans out to searchable plugins with deadlines and answers partial results as data. Images are fetched by the hub only from the configured base address, re-encoded and cached on disk. Kept is a read-only plugin with three label kinds; Paperless is a non-lookup integration with several named connections (own prefix and integer space each) and several series per connection (name, letters-only marker, non-overlapping range, padding); the ASN job allocates numbers inside a series' range from four sets (assigned, printed-not-scanned, lost, free) on numbered sheets under the sheet write lock.

**Tech Stack:** FastAPI, pydantic, SQLModel/Alembic, httpx + respx, Pillow, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md` (approved 2026-12-15). Section numbers below ("spec 7") refer to it.
**Mockups:** `docs/designs/1.9.0/p4-01` … `p4-07c` (approved 2026-12-15) and `p4-07d` (series picker, connections and series settings; added after the operator decision of 2026-12-15, spec 10.7, needs its own approval before Tasks 27 and 28 start). UI tasks build to them.
**Builds on:** PR #541 (`fix/236-snipeit-location-codes`, to be merged into `milestone/1.9.0` before execution). It adds `SnipeITAmbiguousLocationError(SnipeITNotFoundError)` in `integrations/snipeit/plugin.py` and the private `_lookup_location_by_code(value, code) -> LabelData` / `_location_label(payload, value, base)`; its PR text names a 409 mapping and pagination that are **not** in the branch head `99ef9561` when this plan was written. Task 10 starts by reading the merged state and uses whatever it exposes; it does not redo the resolve.

## Global Constraints

- Branch `feat/1.9.0-p4` off `milestone/1.9.0` (after #541 is merged); PR targets `milestone/1.9.0`. Execution starts only after the draft mockup PR #540 is merged.
- Every review finding (Critical, Important AND Minor) is fixed in the fix round of its task, never parked; no triage or collect issues.
- Issue checklist boxes (#28, #244, #242, #236, #343, #173, #151) are ticked as soon as an item is done and must be 0 open before closing: `gh issue view <n> --repo strausmann/labelyard --json body -q '[.body|scan("- \\[ \\]")]|length'`.
- Locally only lint, format, type check and the changed or new test files run; the full suite runs in CI. Vitest/Playwright likewise: changed files only.
- English prose in every repo artifact (code comments, docs, commit messages, tests, ADRs). Website pages exist in en and de (`website/src/content/docs/…` and `…/de/…`); app strings get de and en entries (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`).
- Commit author `projects@strausmann.ch`; no Claude trailers; Conventional Commits; stage explicit paths, never `git add -A`; run `git status --short` before each commit and read it.
- Never add files under `.superpowers`.
- No real data in code, tests, docs or fixtures: hostnames, addresses, names, ids, tokens are made up (`example.invalid`, canary names such as `Zed Canary`). Recorded upstream responses are invented.
- Every outbound call (upstream search, details, image fetch, Paperless read) is tested with happy, 4xx/5xx and network/timeout cases; every mutation (ASN reserve, lost, release, cache write, purge) the same. Each regression test is run once against the unfixed code (counter-test) and the result noted in the commit body.
- Nothing is written to Kept, Snipe-IT, Grocy, Spoolman or Paperless. A fake upstream that fails on any non-GET request is used in the plugin tests.
- Fixed error texts (ADR 0068, CWE-209): no upstream address, path, answer, query text, token or key in any response, log line or error.
- Person names: with the switch off no person value exists in any DTO, log, error or snapshot (spec 6.2).
- Paperless numbering (operator decision 2026-12-15, spec 10.7): one prefix per Paperless instance; the label text starts with the instance prefix; a series marker is letters only (digits refused, `asn_marker_has_digits`); ranges of series on the same connection never overlap (`asn_series_overlap`); free numbers and the highest number are taken only inside the series' range; reservations are unique by (connection, number).
- Alembic: exactly one new revision in this package (Task 22; it holds `asn_reservations`, `asn_series`, `paperless_connections` and `sheets.asn`); `down_revision` is the head at execution time (`alembic heads`; P3's last is `20261213i4`).
- After every API change regenerate `frontend/src/api/schema.gen.ts` and commit it in the same task.
- Route order: `GET /api/v1/lookup/search` is registered before `/{app}` in `api/routes/lookup.py`; all new routes appear in OpenAPI with fixed error codes and are covered by `test_route_auth_coverage_guardrail.py`.
- ADRs: next free is 0077 and register D68 (re-check open PRs and `docs/decisions/` before taking a number). The owner side (this builder, on the owner's decision) writes each ADR inside the task that implements it, from `docs/decisions/_template.md`, English, one decision, plus the README index row and `register.md` row.
- UI tasks load the design skills first: `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`; the abnahme check is `impeccable:impeccable`. Search fields and the ASN count field are checked with the on-screen keyboard open on 390 px viewports (short viewport, field and first hits/first result visible).
- Hardware results (place/thing labels) go into `docs/learnings/print-feasibility.md` after a real print.

## Review Focus

1. Search text that is a name but looks like an id (`12`, `#12`, `loc:abc`, `ASN00107`): exact match must not hide the text hits, and two recognising plugins give two exact hits (Task 7 `test_two_recognising_plugins_give_two_exact_hits`).
2. A person name with the switch off in search facts, group summaries, inbox snapshot, rule properties, logs and error texts (Task 8 canary guard `test_canary_never_appears_with_switch_off`).
3. An image path from a plugin or a redirect that leaves the configured host, `..`, an SVG with an image content type, and a decompression bomb (Task 2 SSRF and decode tests).
4. Two ASN jobs at once, and a job that ends `unconfirmed` or half printed: no number is reused and none is printed twice (Task 25 `test_two_concurrent_jobs_never_share_a_number`, `test_unconfirmed_job_keeps_all_numbers`); a marker with a digit or an overlapping range must never reach a printed label (Task 23 `test_marker_with_digit_refused`, `test_overlap_on_same_connection_refused`).
5. A location code that matches several locations or none, and one with thousands of assets or sub-locations: honest state, bounded walk, visible truncation (Task 10, Task 16).

---

### Task 1: Capability table, contract additions and guard test

**Files:**
- Create: `backend/app/integrations/capabilities.py`, `backend/app/images/__init__.py`, `backend/app/images/source.py`
- Modify: `backend/app/integrations/base.py`, `backend/app/schemas/lookup.py` (`LookupResult.app`, `LookupPage.app`, `LookupHit`), `backend/app/api/routes/lookup.py` (`AppLiteral`), `backend/app/api/routes/info.py` (`INTEGRATIONS`, `FEATURES`), `backend/app/schemas/info.py`, `backend/app/settings_store/registry.py` (`INTEGRATIONS`), `backend/app/inbox/sources.py` (keys), `backend/app/integrations/README.md`
- Test: `backend/tests/unit/integrations/test_capabilities.py`, `backend/tests/integration/api/test_info.py`

**Interfaces:**
- Produces (`capabilities.py`): `@dataclass(frozen=True) class Capabilities: lookup: bool; search: bool; details: bool; asn: bool`; `CAPABILITIES: Mapping[str, Capabilities]` in registry order (`snipeit`, `grocy`, `spoolman`, `paperless`; `kept` joins in Task 17); `LOOKUP_APPS: tuple[str, ...]` (names with `lookup`); `def capabilities_of(name: str) -> Capabilities`.
- Produces (`base.py`): `@runtime_checkable class DetailsPlugin(Protocol): async def details(self, identifier: str) -> ItemDetails`; `ImagePlugin(Protocol): async def image(self, identifier: str) -> ImageSource | None`; `RecognisingPlugin(Protocol): def recognises(self, identifier: str) -> bool` (cheap, no network).
- Produces (`schemas/lookup.py`): `FactKind = Literal["text","badge","date","money","quantity"]`; `Fact(key: str, label: str, value: str | None, kind: FactKind, currency: str | None = None, person: bool = False)`; `ItemDetails(title: str, kind: str, fields: list[Fact], image: bool, restricted: list[str])`; `LookupHit` gains `kind: str | None`, `facts: list[Fact]` (default empty), `image: bool` (default false).
- Produces (`images/source.py`): `@dataclass(frozen=True) class UpstreamImage: path: str`; `@dataclass(frozen=True) class Generated: png: bytes`; `ImageSource = UpstreamImage | Generated`.

- [ ] **Step 1: Write the failing tests** in `test_capabilities.py`:
  - `test_flags_match_plugin_protocols`: for each registered plugin, `CAPABILITIES[name].search == isinstance(p, SearchablePlugin)` and `.details == isinstance(p, DetailsPlugin)`.
  - `test_hardcoded_app_lists_agree_with_capabilities`: `get_args(AppLiteral)`, the `Literal` of `LookupResult.app` and `LookupPage.app`, `TemplateSchema.app` equal `LOOKUP_APPS`; `info.INTEGRATIONS == tuple(CAPABILITIES)`; `settings_store.registry.INTEGRATIONS == tuple(CAPABILITIES)`; `RULE_SOURCES` keys are a subset of `LOOKUP_APPS`.
  - `test_paperless_is_asn_only`: `CAPABILITIES["paperless"] == Capabilities(lookup=False, search=False, details=False, asn=True)` and `"paperless" not in LOOKUP_APPS`.
  - `test_info_reports_capabilities`: `/api/v1/info` integrations carry the four flags per entry; `searchable` still present.
  - `test_lookup_hit_defaults_keep_spool_rows_valid`: a `LookupHit` built with the old fields only validates with `facts == []`, `image is False`.
- [ ] **Step 2: Run** `pytest backend/tests/unit/integrations/test_capabilities.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the interfaces above. `AppLiteral` and the schema literals are built from `LOOKUP_APPS` (`Literal[LOOKUP_APPS]` through `Literal.__getitem__`); `info.py` builds its list and per-entry flags from `CAPABILITIES`; `Fact.value` is `None` only for a restricted row.
- [ ] **Step 4: Run** the tests plus `test_info.py`. Expected: PASS. Counter-test: add a name to `INTEGRATIONS` in `info.py` by hand; `test_hardcoded_app_lists_agree_with_capabilities` fails.
- [ ] **Step 5: Docs.** Extend `backend/app/integrations/README.md` (capability row, optional protocols, `recognises`). No user page changes yet.
- [ ] **Step 6: Regenerate** `schema.gen.ts`; commit `feat(integrations): capability table and facts contract (1.9.0 P4)` with the explicit paths.

---

### Task 2: Image fetch and validation core (no cache, no route)

**Files:**
- Create: `backend/app/images/fetch.py`, `backend/app/images/encode.py`, `backend/app/images/errors.py`
- Create: `docs/decisions/0077-integration-images-go-through-a-hub-proxy.md`
- Modify: `docs/decisions/README.md` (index row, step list), `docs/decisions/register.md` (D68), `docs/decisions/0046-*.md` (status header only; see Step 6)
- Test: `backend/tests/unit/images/test_fetch.py`, `backend/tests/unit/images/test_encode.py`

**Interfaces:**
- Produces (`fetch.py`): `async def fetch_image(base_url: str, path: str, *, headers: Mapping[str, str], client_factory: Callable[[], httpx.AsyncClient], etag: str | None = None) -> FetchedImage | NotModified`; `@dataclass(frozen=True) class FetchedImage: data: bytes; content_type: str; etag: str | None; last_modified: str | None`; `class NotModified`.
- Produces (`encode.py`): `def reencode(data: bytes, size: Literal["thumb","detail"]) -> bytes` (Pillow; long edge 160 / 640; output PNG for transparency, else WebP... fixed rule: always WebP lossy q=80, PNG only when the source has alpha); raises `ImageRefused`.
- Produces (`errors.py`): `class ImageError(Exception)` with fixed `code` in {`item_image_not_found`, `image_refused`, `image_upstream_failed`}; `ImageRefused(ImageError)`.
- Constants: `MAX_BYTES = 5 * 1024 * 1024`, `MAX_PIXELS = 40_000_000`, connect/read timeout 5 s, total 10 s, redirects at most 2.

- [ ] **Step 1: Write the failing tests** (respx, invented hosts):
  - Path rules: `test_absolute_url_path_refused`, `test_dotdot_path_refused`, `test_scheme_authority_fragment_refused`, `test_path_is_joined_to_sealed_base` (request goes to `https://snipe.example.invalid/uploads/a.jpg`).
  - Redirects: `test_cross_host_redirect_refused`, `test_same_host_redirect_followed_up_to_two`, `test_third_redirect_refused`.
  - Address policy (resolver injected): `test_private_dns_answer_refused_when_base_is_public`, `test_loopback_allowed_when_base_is_loopback`.
  - Limits: `test_size_cap_aborts_stream_early` (assert bytes read < cap + one chunk), `test_content_type_must_be_jpeg_png_webp`, `test_magic_bytes_must_match_type`, `test_svg_refused_even_with_image_type`, `test_decompression_bomb_refused` (pixel cap), `test_timeout_maps_to_image_upstream_failed`, `test_network_error_maps_to_image_upstream_failed`, `test_upstream_404_maps_to_item_image_not_found`, `test_upstream_5xx_maps_to_image_upstream_failed`, `test_etag_304_returns_not_modified`.
  - Output: `test_reencode_is_hub_produced_and_bounded` (long edge ≤ 160 / 640, bytes differ from input, no EXIF), `test_error_text_never_contains_address_path_or_answer`.
- [ ] **Step 2: Run** `pytest backend/tests/unit/images -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `fetch_image` and `reencode` per spec 7 (stream with an early abort; magic check for JPEG `FFD8FF`, PNG `89504E47`, WebP `RIFF…WEBP`; `Image.MAX_IMAGE_PIXELS` kept at the cap and `DecompressionBombError` mapped to `ImageRefused`). The resolver is injectable for tests.
- [ ] **Step 4: Run** the tests. Expected: PASS. Counter-test: disable the host comparison in the redirect rule; `test_cross_host_redirect_refused` fails.
- [ ] **Step 5: ADR 0077** (owner side, draft in spec section 15): decisions 1–6 of the draft, `Decision labels: D68`, `Applies to: backend/app/images/, routes/lookup_image.py`, `Related: 0033, 0068, 0069, 0074`. Enforced by: the SSRF and cache tests of Task 3. Index row and `register.md` row D68 (`Accepted`, date of the day).
- [ ] **Step 6: Supersede.** In `0046-*.md` change only the status header so it reads that the image-proxy rejection is superseded by 0077 (the ADR rules have no partial supersede: header wording is the owner's, kept to one line; no other text of 0046 changes).
- [ ] **Step 7: Commit** `feat(images): fetch and validate integration images (1.9.0 P4)`; ADR files in the same commit.

---

### Task 3: Image cache, route, purge and the Spoolman swatch source

**Files:**
- Create: `backend/app/images/cache.py`, `backend/app/images/service.py`, `backend/app/api/routes/lookup_image.py`
- Modify: `backend/app/main.py` (router, cache dir for the non-root UID), `backend/app/settings_store/registry.py`, `backend/app/integrations/spoolman/plugin.py`, `backend/app/integrations/spoolman/swatch.py` (reuse), `backend/app/integrations/live_config.py` (base-address/token change hook), `Dockerfile` (directory ownership), `website/src/content/docs/integrations/spoolman.mdx` and `de/…`
- Test: `backend/tests/unit/images/test_cache.py`, `backend/tests/integration/api/test_lookup_image.py`, `backend/tests/unit/integrations/test_spoolman_image.py`

**Interfaces:**
- Consumes: Task 2 `fetch_image`, `reencode`; Task 1 `ImagePlugin`, `ImageSource`.
- Produces: `class ImageCache` with `get(app, id, size) -> CachedImage | None`, `put(app, id, size, data, etag, base_key)`, `purge(app)`, `evict()`; file path `data/image-cache/<app>/<sha256(id)[:32]>-<size>.<ext>`; `class ImageService` with `async def image(app: str, identifier: str, size: Literal["thumb","detail"]) -> ServedImage` (single flight per (app,id,size); at most 4 concurrent upstream fetches per integration; negative answer cached 10 min).
- Route: `GET /api/v1/lookup/{app}/{entity_id}/image?size=thumb|detail` (read scope); `DELETE /api/v1/lookup/{app}/image-cache` (admin). Settings: `images.cache_budget_mib` (int, default 200), `images.cache_ttl_days` (int, default 7).
- Spoolman: `SpoolmanPlugin.image(identifier) -> Generated` drawn from `filament.color_hex` via `swatch.py` (multi-colour: first colour).

- [ ] **Step 1: Write the failing tests:**
  - Cache: `test_second_request_served_from_cache`, `test_etag_revalidation_304_keeps_copy`, `test_budget_eviction_is_lru`, `test_ttl_expires_untouched_entry`, `test_id_is_hashed_in_file_name` (id `../../etc/x` never forms a path), `test_cache_cleared_when_base_address_changes`, `test_cache_cleared_when_token_changes`, `test_negative_answer_cached_ten_minutes`, `test_single_flight_one_upstream_call_for_ten_requests`, `test_cache_dir_writable_by_non_root` (mode check), `test_cache_write_failure_still_serves_image` (disk-full error path).
  - Route: `test_image_requires_read_scope`, `test_inbox_scope_key_refused` (403), `test_purge_requires_admin`, `test_headers` (`Cache-Control: private, max-age=3600`, `ETag`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`, `Content-Disposition: inline`), `test_missing_image_is_404_item_image_not_found`, `test_upstream_error_is_502_fixed_text`, `test_no_token_address_or_upstream_text_in_response_or_logs` (caplog), `test_unknown_size_is_422`, `test_plugin_without_image_is_404`.
  - Spoolman: `test_swatch_is_valid_png_matching_color_hex`, `test_spool_without_color_has_no_image`.
- [ ] **Step 2: Run** the three files. Expected: FAIL.
- [ ] **Step 3: Implement** per spec 7 (cache keyed to the integration base address; hook into `StoreBoundPlugin._on_settings_changed` for address/token keys; route owns error mapping to fixed messages).
- [ ] **Step 4: Run** the tests. Expected: PASS. Counter-test: store the raw id in the file name; `test_id_is_hashed_in_file_name` fails.
- [ ] **Step 5: Docs.** `website/.../spoolman.mdx` (en, de): spool picture is a colour swatch drawn by the hub; new `website/src/content/docs/admin/image-cache.md` (en, de): what is cached, budget, TTL, purge. Add both to the Starlight sidebar config the repo uses.
- [ ] **Step 6: Regenerate** `schema.gen.ts`; commit `feat(images): cache, image route and Spoolman swatch (1.9.0 P4, #28)`.

---

### Task 4: Snipe-IT search, facts, image source and `recognises`

**Files:**
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/integrations/capabilities.py`, `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_search.py`

**Interfaces:**
- Consumes: Task 1 contract; PR #541 `LOCATION_PREFIX`.
- Produces: `SnipeITPlugin.search(query, *, offset, limit) -> SearchHits` (assets via `GET /api/v1/hardware?search=<q>&limit=&offset=&sort=updated_at&order=desc`, then locations via `GET /api/v1/locations?search=<q>&limit=` when `offset == 0`; hit `kind` `asset` or `location`; `total` = upstream `total` of assets plus locations found); `recognises(identifier) -> bool` (`loc:` prefix, asset-tag charset `_ASSET_TAG`, digits); `image(identifier) -> UpstreamImage | None` (the asset's `image` field reduced to its path under the base address; `None` when empty). Asset facts: `tag`, `model`, `serial`, `status` (badge), `location`; location facts: `code`, `parent`, `asset_count`. `CAPABILITIES["snipeit"]` gets `search=True, details=False` (details in Task 8).

- [ ] **Step 1: Write the failing tests** (respx, invented payloads):
  - `test_search_passes_query_limit_offset`, `test_hits_carry_kind_and_decision_facts`, `test_asset_without_image_has_image_false`, `test_locations_added_on_first_page_only`, `test_total_counts_upstream_not_slice`, `test_text_bounded_like_label_text` (ADR 0070), `test_recognises_tag_id_and_loc_prefix_without_network`.
  - Error paths: `test_search_upstream_401_403_429_500_map_to_lookup_failed`, `test_search_timeout_and_connect_error_map_to_lookup_failed`, `test_malformed_rows_are_skipped_not_crash`, `test_query_not_echoed_in_error`.
  - `test_image_path_is_relative_to_base` (absolute upstream URL on another host → `None`, never fetched).
  - `test_search_issues_only_get_requests` (fake upstream fails on non-GET).
- [ ] **Step 2: Run** `pytest backend/tests/unit/integrations/test_snipeit_search.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the methods above following the spoolman plugin's bounded-read and fixed-error pattern; image path reduction rejects any value that is not under the configured base.
- [ ] **Step 4: Run.** Expected: PASS. Counter-test: drop the base-address check in `image`; `test_image_path_is_relative_to_base` fails.
- [ ] **Step 5: Docs.** `snipe-it.md` (en, de): search by name, serial, model; hits with picture; the read-only token needs only read.
- [ ] **Step 6: Commit** `feat(snipeit): search with facts and images (1.9.0 P4, #242)`.

---

### Task 5: Grocy search, facts and image source (with a short spike)

**Files:**
- Modify: `backend/app/integrations/grocy/plugin.py`, `backend/app/integrations/capabilities.py`, `website/src/content/docs/integrations/grocy.mdx` and `de/…`
- Test: `backend/tests/unit/integrations/test_grocy_search.py`

**Interfaces:**
- Produces: `GrocyPlugin.search(query, *, offset, limit) -> SearchHits` (products by name through `GET /api/objects/products?query[]=name~<q>` and barcodes through `GET /api/objects/product_barcodes?query[]=barcode=<q>`; product `kind` `product`; facts `name`, `location`, `stock` (quantity with unit)); `recognises(identifier)`; `image(identifier) -> UpstreamImage | None` (`/api/files/productpictures/<base64 file name>`). `CAPABILITIES["grocy"]` gets `search=True`.

- [ ] **Step 1: Spike** (read-only against the maintainer's Grocy; nothing real is committed): confirm the name filter syntax, the barcode table route, the stock call for a product (`/api/stock/products/<id>`), and the picture path form. Write the invented fixtures from what was learned and a four-line note in the PR description.
- [ ] **Step 2: Write the failing tests:** `test_search_by_name_and_by_barcode_merged_without_duplicates`, `test_hit_facts_name_location_stock`, `test_stock_missing_still_returns_hit`, `test_picture_path_is_base64_file_name_under_base`, `test_product_without_picture_has_image_false`, `test_search_upstream_401_429_500_map_to_lookup_failed`, `test_search_timeout_maps_to_lookup_failed`, `test_query_not_echoed`, `test_search_issues_only_get_requests`.
- [ ] **Step 3: Run** the file. Expected: FAIL.
- [ ] **Step 4: Implement** the three methods; the filter value is URL-quoted; limits bounded to the plugin's page cap.
- [ ] **Step 5: Run.** Expected: PASS. Counter-test: pass the query unquoted; the test with `&`/`=` in the query fails.
- [ ] **Step 6: Docs** (`grocy.mdx`, en, de) and commit `feat(grocy): search with facts and pictures (1.9.0 P4, #242)`.

---

### Task 6: Spoolman hit facts

**Files:**
- Modify: `backend/app/integrations/spoolman/plugin.py` (`_hit`), `backend/app/integrations/capabilities.py`
- Test: `backend/tests/unit/integrations/test_spoolman_search.py` (extend)

**Interfaces:**
- Produces: `_hit(spool, spool_id, base) -> LookupHit` now sets `kind="spool"`, `image=True` when a `color_hex` exists, `facts` `material`, `colour`, `vendor`, `remaining` (quantity, grams). Old fields unchanged. `recognises(identifier)` for `#12`/digits.

- [ ] **Step 1: Write the failing tests:** `test_hit_has_spool_kind_and_four_facts`, `test_old_fields_unchanged` (the existing assertions stay), `test_no_color_means_image_false`, `test_recognises_hash_id_and_digits`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** the facts. **Step 4: Run.** Expected: PASS; existing Spoolman search tests still pass.
- [ ] **Step 5: Commit** `feat(spoolman): hit facts for recognising a spool (1.9.0 P4, #242)`. (User docs for the spool list ride on Task 12.)

---

### Task 7: Aggregating search endpoint and ADR

**Files:**
- Create: `backend/app/services/search_service.py`, `docs/decisions/0078-search-across-integrations-answers-partial-results.md`
- Modify: `backend/app/api/routes/lookup.py` (route before `/{app}`), `backend/app/schemas/lookup.py`, `docs/decisions/README.md`, `docs/decisions/register.md` (D69), `website/src/content/docs/using/search.md` (create if absent) and `de/…`
- Test: `backend/tests/unit/services/test_search_service.py`, `backend/tests/integration/api/test_lookup_search_all.py`

**Interfaces:**
- Consumes: Task 1 contract, Tasks 4–6 plugins.
- Produces: `GET /api/v1/lookup/search?q=&limit=` (read scope; `q` length 2–200; `limit` 1–20, default 5) answering `AggregateSearch(query_is_exact_id: bool, exact: list[LookupHit], groups: list[SearchGroup])`; `SearchGroup(app, display_name, total, hits, status)` with `status` in {`ok`,`unreachable`,`timeout`,`error`}; `async def search_all(query: str, limit: int) -> AggregateSearch`. (`exact` is a list so several recognising plugins give several exact hits; the spec's single `exact` field becomes a list, noted in the ADR.) Deadlines: 8 s overall, 5 s per integration, all integrations in parallel (`asyncio.TaskGroup`, bounded to the number of searchable configured plugins).

- [ ] **Step 1: Write the failing tests:**
  - `test_fan_out_runs_in_parallel` (three fake plugins each sleeping 0.2 s finish in < 0.5 s), `test_unconfigured_integration_is_absent`, `test_slow_integration_is_timeout_group_others_still_answer`, `test_failing_integration_is_group_with_fixed_status`, `test_all_failing_is_still_200_with_all_groups_failed`, `test_overall_deadline_returns_partial_groups`.
  - `test_exact_id_is_exact_and_removed_from_group`, `test_two_recognising_plugins_give_two_exact_hits`, `test_exact_integration_group_listed_first_then_registry_order`, `test_total_is_upstream_total_not_slice`.
  - API: `test_requires_read_scope`, `test_inbox_scope_refused`, `test_query_under_two_chars_is_422`, `test_query_not_in_any_body_or_log` (assert on 200 and error bodies and caplog), `test_status_strings_are_fixed`, `test_route_is_not_shadowed_by_app_route` (`/lookup/search` is not parsed as app `search`).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** per spec 5.3; each group call runs under `asyncio.timeout(5)`; an unexpected exception maps to `error` with a fixed text and a log line carrying query length only.
- [ ] **Step 4: Run.** Expected: PASS. Counter-test: remove the per-integration timeout; the slow-integration test fails by deadline.
- [ ] **Step 5: ADR 0078** (extends 0074 item 1): the aggregate endpoint, per-integration deadlines, partial results as data, exact match first, `exact` as a list. D69. Index and register rows.
- [ ] **Step 6: Docs** `using/search.md` (en, de): one search across apps, partial results, what "Show all" does. **Step 7:** regenerate `schema.gen.ts`; commit `feat(lookup): search across integrations (1.9.0 P4, #343)`.

---

### Task 8: Item details endpoint, the person switch and the canary guard (Snipe-IT first)

**Files:**
- Create: `backend/app/integrations/details.py` (shared builders), `docs/decisions/0079-person-names-are-hidden-by-default.md`
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/settings_store/registry.py`, `backend/app/api/routes/lookup.py`, `backend/app/schemas/lookup.py`, `backend/app/integrations/capabilities.py`, `docs/decisions/README.md`, `docs/decisions/register.md` (D70), `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_details.py`, `backend/tests/integration/api/test_person_names_guard.py`

**Interfaces:**
- Produces: `GET /api/v1/lookup/{app}/{entity_id}/details` (read scope) answering `ItemDetails`; `SnipeITPlugin.details(identifier) -> ItemDetails` with the fields of spec 6.1 (asset: tag, name, model, manufacturer, serial, category, status badge, assigned_to (`person=True`), location, default_location, company, supplier, purchase_date, purchase_cost (money + `currency`), last_audit, next_audit; location: name, code, parent, address, asset_count); setting `integrations.snipeit.show_person_names` (bool, default false, admin-only); registry helper `person_switch_key(app) -> str | None`; `details.py: def build_fields(rows: Sequence[RawField], *, show_person: bool) -> tuple[list[Fact], list[str]]` (drops empty values, masks person rows: `value=None`, key appended to `restricted`).
- Guard helper: `PERSON_FACT_APPS: frozenset[str]` computed from plugin `person_fact_keys`.

- [ ] **Step 1: Write the failing tests:**
  - Mapping: `test_asset_fields_in_fixed_order`, `test_missing_fields_omitted_never_none_text`, `test_money_and_date_are_typed_values_not_formatted`, `test_location_fields`, `test_base_address_and_key_never_in_details`.
  - Switch: `test_assigned_to_masked_when_switch_off` (`value is None`, `restricted == ["assigned_to"]`), `test_assigned_to_present_when_switch_on`, `test_status_stays_when_switch_off`, `test_switch_is_admin_only_setting`, `test_switch_defaults_false`.
  - Errors: `test_details_404_401_500_timeout_map_to_fixed_errors`, `test_details_issues_only_get_requests`.
  - Guard (`test_person_names_guard.py`): `test_canary_never_appears_with_switch_off` builds every DTO of every integration in `PERSON_FACT_APPS` (details, search hits and group facts, inbox snapshot via `lookup_snapshot`, rule properties, webhook call log projection) from a fixture carrying the name `Zed Canary` and asserts it appears in no response, caplog output or exception text; `test_person_fact_without_switch_fails` (a fake plugin returning `person=True` with no switch key makes the guard fail).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** the setting, the builder and Snipe-IT mapping; the person value is read from the upstream payload only inside the branch where `show_person` is true.
- [ ] **Step 4: Run.** Expected: PASS. Counter-test: copy the person value before the switch check; both canary tests fail.
- [ ] **Step 5: ADR 0079** (settles D10): setting, plugin-projection enforcement point, masked row, only integrations declaring a person field, not retroactive. D70.
- [ ] **Step 6: Docs** `snipe-it.md` (en, de): "Item details" panel text, default off, what is shown. **Step 7:** regenerate `schema.gen.ts`; commit `feat(lookup): item details and hidden person names (1.9.0 P4, #244)`.

---

### Task 9: Details for Grocy and Spoolman

**Files:**
- Modify: `backend/app/integrations/grocy/plugin.py`, `backend/app/integrations/spoolman/plugin.py`, `backend/app/integrations/capabilities.py`
- Test: `backend/tests/unit/integrations/test_grocy_details.py`, `backend/tests/unit/integrations/test_spoolman_details.py`

**Interfaces:**
- Produces: `GrocyPlugin.details` (product: name, product_group, location, stock with unit, best_before_default, barcodes; battery and chore keep their small pages and are not in details), `SpoolmanPlugin.details` (vendor, filament, material, colour, remaining weight, location, lot_number; **not** the comment). Neither declares a person field. `CAPABILITIES` flips `details=True` for both.

- [ ] **Step 1: Write the failing tests:** per plugin `test_fields_in_fixed_order`, `test_missing_fields_omitted`, `test_spool_comment_never_in_details`, `test_grocy_barcodes_listed`, `test_details_error_paths` (401/404/500/timeout fixed), `test_details_get_only`, and `test_no_person_fact_declared` (extends the Task 8 guard's enumeration: neither app is in `PERSON_FACT_APPS`).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** with `build_fields`. **Step 4: Run.** PASS. Counter-test: include the comment field; `test_spool_comment_never_in_details` fails.
- [ ] **Step 5: Docs** (`grocy.mdx`, `spoolman.mdx`, en, de: "Item details") and commit `feat(lookup): item details for Grocy and Spoolman (1.9.0 P4, #244)`.

---

### Task 10: Snipe-IT location assets endpoint and honest outcomes

**Files:**
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/api/routes/lookup.py`, `backend/app/schemas/lookup.py`, `backend/app/services/lookup_service.py`, `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_location_assets.py`, `backend/tests/integration/api/test_lookup_location_assets.py`

**Interfaces:**
- Consumes (from #541, verified at the start of the task): `SnipeITAmbiguousLocationError`, `LOCATION_PREFIX`, the location resolve by id or code. If the merged PR also maps the ambiguous case to a 409 route error or pages the code search, reuse that mapping; otherwise add it here.
- Produces: `SnipeITPlugin.location_assets(code_or_id: str, *, offset: int, limit: int, include_sublocations: bool) -> LocationAssets` where `LocationAssets(location: LookupHit, sublocations: list[LookupHit], hits: list[LookupHit], total: int, truncated: bool)`; route `GET /api/v1/lookup/snipeit/loc/{id}/assets?page=&page_size=&include_sublocations=` (read scope). Bounds: 200 child locations, 1000 assets per request. Error codes: `location_not_found` (404, body text fixed, no echo of the code), `location_ambiguous` (409, `candidates: [{id, name}]`), `integration_not_configured` (503), `integration_lookup_failed` (502).

- [ ] **Step 1: Write the failing tests:**
  - `test_assets_listed_with_name_tag_model_status_location`, `test_paging_uses_offset_limit`, `test_sublocations_listed_as_loc_links`, `test_include_sublocations_adds_child_assets_with_child_code`, `test_child_bound_sets_truncated`, `test_asset_bound_sets_truncated`, `test_default_excludes_sublocations`.
  - Outcomes: `test_unknown_code_is_location_not_found_after_real_search`, `test_ambiguous_code_is_409_with_candidates`, `test_not_configured_is_503`, `test_upstream_5xx_and_timeout_are_502_integration_lookup_failed`, `test_error_bodies_do_not_echo_code`, `test_requires_read_scope`, `test_get_only`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** (`hardware?location_id=<id>`; children found by a bounded `locations?search=<code>-` and a name-prefix filter; route maps exceptions, never `Not found in Snipe-IT` for a value that was not sent).
- [ ] **Step 4: Run.** PASS. Counter-test: remove the child bound; `test_child_bound_sets_truncated` fails by assertion on the request count.
- [ ] **Step 5: Docs** `snipe-it.md` (en, de): scan a location label, list, sub-locations, print from the list. **Step 6:** regenerate `schema.gen.ts`; commit `feat(snipeit): assets at a location (1.9.0 P4, #236)`.

---

### Task 11: Frontend foundation: capabilities from `/info`, search client and hooks

**Files:**
- Modify: `frontend/src/features/lookup/apps.ts` (`LOOKUP_APPS` removed, `useLookupApps()` added; `QR_PATH_APP` stays), `frontend/src/features/settings/integrations/apps.ts`, `frontend/src/features/lookup/cart.ts`, `frontend/src/features/lookup/api.ts`
- Create: `frontend/src/features/search/api.ts`, `frontend/src/features/lookup/details.ts`, `frontend/src/features/lookup/ItemImage.tsx`
- Test: `frontend/src/features/lookup/apps.test.ts`, `frontend/src/features/search/api.test.tsx`, `frontend/src/features/lookup/ItemImage.test.tsx`

**Interfaces:**
- Produces: `useLookupApps(): readonly LookupApp[]` (from `/info` capabilities with `lookup`); `useIntegrationSearch(app, q)` (TanStack Query, debounce 300 ms, min 2 chars) returning `LookupPage`; `useSearchAll(q)` returning `AggregateSearch`; `useItemDetails(app, id)`; `ItemImage({app, id, size, alt})` component (loads `/image?size=`, quiet placeholder on 404 or error, fixed box so layout does not shift).

- [ ] **Step 1: Write the failing tests:** `useLookupApps returns the apps with the lookup capability`, `useLookupApps does not contain paperless`, `useIntegrationSearch waits 300 ms and ignores one character`, `useIntegrationSearch drops a stale answer when the query changed`, `useSearchAll maps a failed group to its status`, `ItemImage shows the placeholder on 404`, `ItemImage shows the placeholder on a network error`, `ItemImage keeps its box size while loading`.
- [ ] **Step 2: Run** `pnpm vitest run <files>`. FAIL. **Step 3: Implement.** Replace each `LOOKUP_APPS` use (`isLookupApp`, `IntegrationPage`, search sources) by the hook or a guard that reads the same data.
- [ ] **Step 4: Run** the files plus the existing `apps.test.ts` cases. PASS. **Step 5:** `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): capability-driven app lists and search client (1.9.0 P4)`.

---

### Task 12: Search in one integration (P4-1)

**Files:**
- Create: `frontend/src/features/integrations/IntegrationSearch.tsx`, `frontend/src/features/integrations/SearchHitRow.tsx`
- Modify: `frontend/src/features/integrations/IntegrationPage.tsx` (`Finder`), `frontend/src/features/integrations/ItemList.tsx`, `frontend/locales/*` (en, de), `website/src/content/docs/using/search.md` (en, de)
- Test: `frontend/src/features/integrations/IntegrationSearch.test.tsx`, `frontend/e2e/search-one.spec.ts`

**Interfaces:**
- Consumes: Task 11 hooks. Produces: `<IntegrationSearch app />` (label "Search or enter an ID"; ID-looking input still opens directly via `resolveInput`; hits as you type; first hit active; arrows and Enter; 44 px targets; add-to-inbox button per row using the P3 inbox add API with lookup source = the app and the hit id; skeleton, no-results panel, calm error).

- [ ] **Step 1: Load the design skills** (`taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`) and open `docs/designs/1.9.0/p4-01-search-one.html` states `results`, `loading`, `none`, `error`, `start`, `german`.
- [ ] **Step 2: Write the failing tests:** `an ID-looking input opens the item directly`, `typing Dell shows hits with kind, decision line and thumbnail`, `Enter opens the first hit`, `arrow keys move the active hit`, `no results shows the neutral panel`, `an upstream error shows a calm message and Search again`, `add to inbox posts the hit id and keeps focus`, `a hit without image shows the placeholder`, `the field and first hits stay visible on a 390x420 viewport` (e2e, short-viewport emulation of the on-screen keyboard).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** to the mockup. **Step 5: Run** unit and `pnpm playwright test e2e/search-one.spec.ts` (fake Snipe-IT upstream). PASS; take light/dark screenshots at 1280 and 390 px, plus the keyboard-open shot, into the PR.
- [ ] **Step 6: i18n** extract, fill `de`, compile strict. **Step 7: Docs** `using/search.md` (en, de) for the field. **Step 8:** commit `feat(frontend): search in one integration (1.9.0 P4, #242)`.

---

### Task 13: Search across all integrations (P4-2)

**Files:**
- Modify: `frontend/src/features/search/GlobalSearch.tsx`, `SearchDialog.tsx`, `SearchResults.tsx`, `registry.ts`, `useSearch.ts`
- Create: `frontend/src/features/search/AllResults.tsx`
- Test: `frontend/src/features/search/AllResults.test.tsx`, `frontend/e2e/search-all.spec.ts`

**Interfaces:**
- Consumes: Task 11 `useSearchAll`, Task 7 route. Produces: grouped result with counts, exact match(es) first, "Show all N" (links to the integration page with `q`), a failed group as a calm notice with "Search again", full-height sheet on phones.

- [ ] **Step 1: Load design skills;** open `p4-02-search-all.html` states `results`, `exact`, `partial`, `loading`, `none`, `down`.
- [ ] **Step 2: Write the failing tests:** `groups show their honest counts`, `an exact match is listed first and not repeated in its group`, `two exact matches are both shown`, `a timed-out group shows the notice and the others stay`, `all groups failed says so`, `Show all N opens the per-integration list with the query`, `Search again re-runs only the failed group`, `phone sheet fills the height and keeps the field visible with the keyboard open` (e2e).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e. PASS; screenshots as in Task 12.
- [ ] **Step 6:** i18n; docs `using/search.md` additions; commit `feat(frontend): search across integrations (1.9.0 P4, #343)`.

---

### Task 14: Item page with details and picture (P4-3)

**Files:**
- Modify: `frontend/src/features/lookup/ItemView.tsx`, `frontend/src/features/lookup/ItemPreview.tsx`
- Create: `frontend/src/features/lookup/DetailsPanel.tsx`
- Test: `frontend/src/features/lookup/DetailsPanel.test.tsx`, `frontend/src/features/lookup/ItemView.test.tsx` (extend), `frontend/e2e/item-details.spec.ts`

**Interfaces:**
- Consumes: `useItemDetails`, `ItemImage`. Produces: title and picture, then Preview, Print, then "Details from <app>"; masked row for a `restricted` fact with one sentence; money and dates formatted from typed values in the viewer's locale (`Intl`); omitted fields; image error shows the placeholder; on a phone the print controls are never pushed below the details.

- [ ] **Step 1: Load design skills;** open `p4-03-item-details.html` states `hidden`, `shown`, `noimage`, `imgerror`.
- [ ] **Step 2: Write the failing tests:** `a restricted fact renders as masked row with the hint`, `a shown person row displays the name`, `money is formatted in the locale from value and currency`, `a date is formatted from ISO in the locale`, `missing fields are not rendered`, `print controls come before details on 390px`, `image error shows the placeholder`, `details failure does not block printing`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e (Snipe-IT item: model, serial, location visible). PASS; screenshots.
- [ ] **Step 6:** i18n; docs (`using/` item page, en, de); commit `feat(frontend): item page with details and picture (1.9.0 P4, #244, #28)`.

---

### Task 15: "Item details" panel with the person switch (P4-4)

**Files:**
- Create: `frontend/src/features/settings/integrations/ItemDetailsPanel.tsx`
- Modify: `frontend/src/features/settings/integrations/ConnectionTab.tsx`, `frontend/src/features/settings/api.ts`
- Test: `frontend/src/features/settings/integrations/ItemDetailsPanel.test.tsx`, `frontend/e2e/integration-settings.spec.ts` (extend)

**Interfaces:**
- Produces: panel below the connection, shown only when the integration's `/info` entry lists a person fact key (`person_facts: string[]` added to the `/info` integration entry in this task, backend one-line change in `routes/info.py` plus test `test_info_lists_person_fact_keys`); switch saved with the page's Save button and part of the unsaved-changes guard; off by default.

- [ ] **Step 1: Load design skills;** open `p4-04-person-names-switch.html` states `off`, `on`.
- [ ] **Step 2: Write the failing tests:** `the panel appears for snipeit and not for grocy, spoolman, kept`, `the switch is off by default`, `saving writes integrations.snipeit.show_person_names`, `leaving with an unsaved switch change asks first`, `a non-admin sees no panel`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** (and the `/info` field). **Step 5: Run.** PASS; screenshots. **Step 6:** i18n; docs (`snipe-it.md` en, de if text changed); regenerate `schema.gen.ts`; commit `feat(settings): item details panel with the person switch (1.9.0 P4, #244)`.

---

### Task 16: Snipe-IT location page (P4-5)

**Files:**
- Create: `frontend/src/features/lookup/LocationPage.tsx`, `frontend/src/features/lookup/useLocationAssets.ts`
- Modify: `frontend/src/app/router.tsx` (scan path `loc:`), `frontend/src/features/scan/ScanScreen.tsx`
- Test: `frontend/src/features/lookup/LocationPage.test.tsx`, `frontend/e2e/location.spec.ts`

**Interfaces:**
- Consumes: Task 10 route. Produces: the five states (`default`, `sublocations`, `several`, `notfound`, `down`) with distinct messages; tri-state select with the count ("3 of 6 selected"); add to inbox (P3 inbox API, source `snipeit`, asset ids) or print now with the usual printer and layout; "Print a label for this location"; paging over 50 rows with a visible note; "select all N" only up to the #383 bulk threshold; truncation note when `truncated`.

- [ ] **Step 1: Load design skills;** open `p4-05-snipeit-location.html` all five states.
- [ ] **Step 2: Write the failing tests:** `notfound shows the code as text and never says Not found in Snipe-IT for an unsent value`, `several lists candidates and asks which one`, `down says Snipe-IT could not be reached`, `select all selects the shown page and states the count`, `add to inbox sends the selected asset ids`, `print location label prints the location's own label`, `sublocations toggle re-queries with include_sublocations`, `truncation note is shown when the response is truncated`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on the fake upstream. PASS; screenshots. **Step 6:** i18n; commit `feat(frontend): Snipe-IT location page (1.9.0 P4, #236)`.

---

### Task 17: Kept connection settings, plugin lookup, search, details and image

**Files:**
- Create: `backend/app/integrations/kept/__init__.py`, `backend/app/integrations/kept/plugin.py`, `backend/app/integrations/kept/codes.py`, `docs/decisions/0080-kept-is-a-read-only-integration.md`
- Modify: `backend/pyproject.toml` (entry point `kept = "app.integrations.kept.plugin:KeptPlugin"`), `backend/app/settings_store/registry.py` (`kept` with `web=True`, secret `token`), `backend/app/settings_store/probes.py`, `backend/app/integrations/capabilities.py` (`kept`: lookup, search, details; `INTEGRATIONS` in registry/info follow), `backend/app/api/routes/qr.py` (`/l/<code>` landing), `backend/app/inbox/sources.py` (lookup source only, no rule source), `docs/decisions/README.md`, `register.md` (D71), `website/src/content/docs/integrations/kept.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_kept_plugin.py`, `backend/tests/unit/integrations/test_kept_codes.py`, `backend/tests/unit/test_kept_settings.py`

**Interfaces:**
- Produces: `fold_short_code(value: str) -> str | None` (accepts `7KQ-4MZ`, `7kq4mz`, `/l/<code>` link, `/t/<id>` link; returns the 6 characters upper-case without hyphen, or `None`); `KeptPlugin(StoreBoundPlugin)` with `name="kept"`, `lookup`, `search`, `details`, `image`, `recognises`; kinds `place`, `container` (`isContainer: true`), `thing`; settings `integrations.kept.url`, `.web_url`, `.token` (scope `read`, sealed, URL-bound like Spoolman, ADR 0073), `.timeout`; probe via a read call (outcomes `connected`, `not_configured`, `access_denied`, `not_reachable`, `error`). No person facts, so no switch.

- [ ] **Step 1: Spike** (read-only against the maintainer's Kept; nothing real committed): confirm the REST routes for search, thing, place, container contents and the picture, and the short-code form. Record invented fixtures; four-line note in the PR. Spec gap: the exact Kept API is not named in the spec.
- [ ] **Step 2: Write the failing tests:** codes: `test_fold_accepts_hyphen_case_and_links`, `test_fold_rejects_wrong_length_and_bad_characters`; plugin: `test_classifies_container_place_thing`, `test_lookup_by_short_code_link_and_thing_id`, `test_search_facts_kind_name_brand_model_place_path`, `test_details_have_no_person_fields`, `test_container_details_include_contents_count`, `test_image_path_under_base`, `test_error_paths_401_404_429_500_timeout`, `test_kept_receives_only_get_requests` (fake Kept fails on any non-GET), `test_token_never_in_errors_logs_or_responses`, `test_changing_address_requires_token_again`, `test_labelprinted_flag_untouched`; settings: `test_kept_keys_registered_with_sealed_token`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** following the Spoolman plugin and settings pattern; register the entry point; update `INTEGRATION_APPS` consumers via `CAPABILITIES` (`test_hardcoded_app_lists_agree_with_capabilities` from Task 1 must pass with `kept`).
- [ ] **Step 5: Run** the files and Task 1's guard. PASS. Counter-test: let `lookup` send a PATCH; `test_kept_receives_only_get_requests` fails.
- [ ] **Step 6: ADR 0080** (extends D2): read-only sealed token scope `read`, nothing written back, three label kinds, no person fields in 1.9.0. D71.
- [ ] **Step 7: Docs.** Rewrite `kept.md` (en, de): Kept is now an integration (connection, search, labels); keep the API-key route for Kept printing through the hub documented as the push path. **Step 8:** regenerate `schema.gen.ts`; commit `feat(kept): read-only Kept integration (1.9.0 P4, #173)`.

---

### Task 18: Kept labels: line rules, container/place/thing mapping, two copies

**Files:**
- Create: `backend/app/integrations/kept/lines.py`
- Modify: `backend/app/integrations/kept/plugin.py` (`lookup` builds `LabelData`; `line_map(kind)`), `backend/app/integrations/kept/README.md` (create: per-key limit of 60 prints per minute), `website/src/content/docs/integrations/kept.md` and `de/…`, `docs/learnings/print-feasibility.md` (after the hardware print)
- Test: `backend/tests/unit/integrations/test_kept_lines.py`, `backend/tests/unit/integrations/test_kept_label.py`

**Interfaces:**
- Produces: `clean_name_line(name: str) -> str`; `container_lines(name, brand, model, code) -> tuple[str, str, str]` (line 1 name; line 2 brand + model with a leading "Box " and a trailing dimension suffix like `(14 × 18 × 10 cm)` dropped; line 3 `Kept ` + code as 3 + 3 with ASCII hyphen); `place_lines(name, path, code)`; `thing_lines(name, brand_model, place_path, code)`; `line_map(kind: Literal["container","place","thing"]) -> LineMap`; defaults per kind: medium QL 62 mm continuous, `orientation="across"`, `layout_preset="compact"`, content type `qr_three_lines`, copies 2 for containers and 1 otherwise. QR payload `<web_url>/l/<shortCode>` built server-side from the web address (ADR 0033), never the internal address.

- [ ] **Step 1: Write the failing tests** (table-driven from the examples in #173; the table lives in the test file): `test_container_lines_table` (leading "Box " dropped; `(14 × 18 × 10 cm)` dropped; brand + model; `Kept 7KQ-4MZ`), `test_dimension_suffix_variants` (`x`, `×`, no spaces, mm/cm), `test_name_without_box_prefix_kept`, `test_place_lines`, `test_thing_lines_show_place_path`, `test_qr_payload_uses_web_url_not_internal`, `test_no_web_url_means_no_qr_payload_error_fixed_text`, `test_container_defaults_two_copies_compact_across_qr_three_lines`, `test_place_and_thing_default_one_copy`, `test_label_text_bounded`, `test_container_label_renders_at_62mm_structurally` (rendered text boxes and QR box compared structurally, not pixel for pixel).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the pure functions and the mapping; `lookup` returns the label data with `secondary` carrying lines 2–3.
- [ ] **Step 4: Run.** PASS. Counter-test: keep the dimension suffix; the table test fails on that row.
- [ ] **Step 5: Hardware.** Print one place and one thing label on the QL 62 mm; record in `docs/learnings/print-feasibility.md` (made-up names, size, result). **Step 6: Docs** `kept.md` (en, de): the three labels and the per-key limit. **Step 7:** commit `feat(kept): container, place and thing labels (1.9.0 P4, #173)`.

---

### Task 19: Kept settings tab and label defaults in the UI (P4-6)

**Files:**
- Modify: `frontend/src/features/settings/integrations/apps.ts`, `tabs.ts`, `ConnectionTab.tsx`, `frontend/src/features/lookup/apps.ts` (`APP_NAMES`, content types for `kept`), print dialog defaults (`frontend/src/features/lookup/ItemView.tsx`), `frontend/src/features/lookup/cart.ts`
- Test: `frontend/src/features/settings/integrations/kept.test.tsx`, `frontend/src/features/lookup/keptDefaults.test.tsx`, `frontend/e2e/kept.spec.ts`

**Interfaces:**
- Produces: `kept` in `INTEGRATION_APPS` with `INTEGRATION_NAMES.kept = "Kept"`, `SECRET_SUFFIX.kept = "token"`, tabs `[connection]`; the print dialog preselects 62 mm, compact, across, `qr_three_lines` and copies 2 for a container, editable; a preview with the line sources (mockup P4-6).

- [ ] **Step 1: Load design skills;** open `p4-06-kept-label.html` states `container`, `place`, `thing`.
- [ ] **Step 2: Write the failing tests:** `kept appears in the integration overview with its connection tab`, `the token field is sealed and re-entry is demanded after an address change`, `a container item preselects two copies and the compact preset`, `a place item preselects one copy`, `the preview shows the three line sources`, `the copies field is editable on a phone with the keyboard open` (e2e).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on a fake Kept. PASS; screenshots. **Step 6:** i18n; commit `feat(frontend): Kept settings and label defaults (1.9.0 P4, #173)`.

---

### Task 20: Paperless spike (read-only, before any ASN task)

**Files:**
- Create: `backend/tests/fixtures/integrations/paperless/` (invented JSON fixtures only), `docs/superpowers/plans/notes/` is **not** used; the findings go into the PR description and the fixtures
- Test: none (the fixtures are consumed by Task 21 and Task 25)

**Interfaces:**
- Produces: written answers to four questions, each stated as a fact plus the invented fixture that shows it: (1) the exact ASN barcode parsing and zero-padding with the instance's prefix; (2) that `GET /api/documents/?archive_serial_number__isnull=false&fields=archive_serial_number&ordering=archive_serial_number&page_size=100` pages without `content` and the largest page the server accepts; (3) whether any API exposes the barcode prefix (else the badge falls back as spec 10.1); (4) `GET /api/documents/next_asn/` with deleted documents (and a trashed document holding an ASN); (5) that the ASN barcode text with a letters-only marker and hyphens (`<prefix><marker>-<number>`) reduces to the integer (read the consumer source and the setting's documentation; the operator already verified `src/documents/barcodes.py`: one prefix per instance, prefix stripped, every non-digit removed, integer parsed).

- [ ] **Step 1: Run** the calls read-only (GET) against the maintainer's Paperless with a read-only token from the secret store; no write call, no content field requested, no output saved verbatim.
- [ ] **Step 2: Write the invented fixtures** (`documents_page_1.json`, `documents_last_page.json`, `next_asn.json`, a 401 and a 500 body) shaped like the real answers with made-up ASNs.
- [ ] **Step 3: Check** `grep -rniE 'example|[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}' backend/tests/fixtures/integrations/paperless` shows only invented values; no hostname, token or document title.
- [ ] **Step 4: Record** the four answers in the PR description and, if the prefix cannot be read, mark the badge fallback "cannot be checked" as binding for Task 26 and Task 27.
- [ ] **Step 5: Commit** `test(paperless): invented fixtures from the ASN spike (1.9.0 P4, #151)`.

---

### Task 21: Paperless read client (per connection) and the default connection's ASN settings

**Files:**
- Create: `backend/app/integrations/paperless/__init__.py`, `backend/app/integrations/paperless/client.py`
- Modify: `backend/app/settings_store/registry.py` (`integrations.paperless.asn_prefix` default `ASN`, `asn_stale_days` int default 30; these describe the connection `default`; `asn_padding` stays as the default series' padding, int default 5), `backend/app/settings_store/probes.py`, `backend/app/main.py` (client lifecycle), `website/src/content/docs/integrations/paperless.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_paperless_client.py`, `backend/tests/unit/test_paperless_settings.py`

**Interfaces:**
- Consumes: Task 20 fixtures. Produces: `class PaperlessClient(base_url: str, token: str, timeout: float)` (one instance per connection; built by `PaperlessConnections.client(connection_id)` in Task 23) with `async def assigned_asns(self, *, cap: int = 100_000) -> frozenset[int]` (request asserts: filter `archive_serial_number__isnull=false`, `fields=archive_serial_number`, ordering by ASN, page size per Task 20, no `content`); `async def highest_asn(self, *, within: tuple[int, int] | None = None) -> int | None` (one descending row, with `ASN__lte`/`__gte` range filters when `within` is given); `async def next_asn(self) -> int`; `async def barcode_prefix(self) -> str | None` (or `None` when not readable); `class TooManyDocumentsError(Exception)`; `class PaperlessUnavailableError(Exception)`. A 30 s in-process cache of the assigned set per request burst.

- [ ] **Step 1: Write the failing tests:** `test_assigned_asns_pages_until_exhausted`, `test_request_has_fields_filter_ordering_and_no_content`, `test_cap_exceeded_raises_too_many_documents_not_partial_set`, `test_highest_reads_one_row_descending`, `test_highest_within_range_adds_range_filters`, `test_next_asn_cross_check`, `test_unauthorised_forbidden_and_5xx_map_to_unavailable`, `test_timeout_and_connect_error_map_to_unavailable`, `test_token_never_in_errors_or_logs`, `test_client_issues_only_get_requests`, `test_cache_expires_after_thirty_seconds`; settings: `test_asn_settings_defaults`, `test_padding_bounds_3_to_10`, `test_prefix_digits_not_allowed` (digits only after the prefix as Paperless parses them, D19).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** (read-only token documented as sufficient). **Step 4: Run.** PASS. Counter-test: drop `fields=`; the request assertion fails.
- [ ] **Step 5: Docs** `paperless.md` (en, de): connection, read-only token, what the hub reads (ASN only), prefix setting. **Step 6:** commit `feat(paperless): read client and ASN settings (1.9.0 P4, #151)`.

---

### Task 22: `asn_reservations`, ASN-tagged sheets, number sets and ADR

**Files:**
- Create: `backend/app/models/asn.py` (`AsnReservation`, `AsnSeries`, `PaperlessConnection`), `backend/app/asn/__init__.py`, `backend/app/asn/numbers.py`, `backend/app/asn/ranges.py`, `backend/app/asn/text.py`, `backend/alembic/versions/2026_12_16_0001-20261216p1_asn_series_reservations.py`, `docs/decisions/0081-asn-numbers-come-from-four-sets.md`
- Modify: `backend/app/models/sheet.py` (`Sheet.asn: bool` column, default false), `backend/app/models/__init__.py`, `backend/app/sheets/grocy_sheet.py` (`choose_grocy_sheet`), `backend/app/inbox/sheet_plan.py`, `backend/app/sheets/sheet_service.py` (filler exclusion), `docs/decisions/README.md`, `register.md` (D72)
- Test: `backend/tests/unit/asn/test_numbers.py`, `backend/tests/unit/asn/test_ranges.py`, `backend/tests/integration/test_asn_migration.py`, `backend/tests/unit/asn/test_text.py`, `backend/tests/unit/sheets/test_asn_sheets_excluded.py`

**Interfaces:**
- Produces: `PaperlessConnection(id uuid pk, slug str unique, name str, url str, token sealed, timeout float, prefix str)` for **additional** connections (the connection `default` is read from the existing `integrations.paperless.*` settings, no data moves); `AsnSeries(id, connection_id (slug), name, marker str, range_from int, range_to int, padding int)` with `CHECK range_from <= range_to` and `CHECK padding BETWEEN 3 AND 10`; `AsnReservation` table `asn_reservations(connection_id, number int, series_id, state str, sheet_id uuid null, cell_index int null, job_id uuid null, created_at, state_changed_at, released_confirmed bool)`, **primary key (connection_id, number)**, `CHECK state IN ('pending','printed','seen','lost','released')`; one row per (connection, number) (a `released` row is reused: re-reserving updates it to `pending`); `async def free_numbers(session, connection_id: str, series: AsnSeries, assigned: frozenset[int], *, mode: Literal["fill_gaps","continue"], count: int) -> list[int]` (pure core `def pick_numbers(assigned, reserved_or_lost, series_range, mode, count) -> list[int]`: only inside the range; `continue` starts after the highest number inside the range or at `range_from`; raises `SeriesExhaustedError`); `def asn_text(prefix: str, marker: str, number: int, padding: int) -> str` (`ASN00107`, or `ASN-GEM-20107` with a marker; always starts with the instance prefix); `def compress(numbers: Sequence[int], *, prefix: str, padding: int) -> str` (`ASN00107, 00112, 00118–00121`); `Sheet.asn` flag; `choose_grocy_sheet` and the inbox sheet planner skip `asn` sheets.

- [ ] **Step 1: Write the failing tests:**
  - Numbers (spec 14): `test_fill_gaps_prints_7_12_then_141` (Paperless 1–100 except 7 and 12, 101–140 `printed`), `test_continue_starts_at_141`, `test_continue_uses_highest_within_range_only`, `test_free_numbers_only_inside_series_range`, `test_used_up_range_raises_series_exhausted_before_any_reserve`, `test_assigned_number_outside_every_series_still_blocks_its_integer`, `test_lost_number_never_free_and_counts_for_highest`, `test_released_number_is_free_again`, `test_seen_reservation_counts_as_assigned`, `test_uniqueness_is_per_connection_by_integer` (the same integer in two connections reserves independently, twice in one connection is refused), `test_prefix_and_marker_change_keep_reservations`.
  - Text: `test_text_starts_with_instance_prefix`, `test_text_with_marker_is_prefix_marker_hyphen_padded_number`, `test_text_without_marker_is_prefix_padded_number`.
  - Ranges: `test_compress_examples` (`ASN00107, 00112, 00118–00121`), `test_compress_single_and_empty`.
  - Migration: `test_upgrade_creates_three_tables_and_sheet_column_downgrade_removes`, `test_existing_sheets_get_asn_false`.
  - Sheets: `test_grocy_filler_skips_asn_sheets`, `test_inbox_sheet_plan_skips_asn_sheets`, `test_explicit_target_asn_sheet_refused_with_sheet_reserved_for_asn` (builder's decision, see Spec gaps in the PR).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the model, migration (`down_revision` = head at execution time), `pick_numbers` and `compress`.
- [ ] **Step 4: Run** `pytest backend/tests/unit/asn backend/tests/unit/sheets/test_asn_sheets_excluded.py backend/tests/integration/test_asn_migration.py -v`. PASS. Counter-test: key reservations by (prefix, number); `test_uniqueness_is_per_connection_by_integer` fails.
- [ ] **Step 5: ADR 0081** (settles D19): four sets, live read, uniqueness by integer within one Paperless connection, several connections and series (letters-only marker, non-overlapping ranges, label text `<instance prefix><marker>-<number>`, numbers only inside the range), outcome rules, ASN-tagged sheets, lost versus confirmed release, Paperless as a non-lookup integration with capability flags. D72. **Step 6:** commit `feat(asn): reservations, number sets and ASN sheets (1.9.0 P4, #151)`.

---

### Task 23: Paperless connections and ASN series: service, validation and API

**Files:**
- Create: `backend/app/asn/connections.py`, `backend/app/asn/series.py`, `backend/app/api/routes/asn_admin.py`
- Modify: `backend/app/main.py` (router, per-connection client cache), `backend/app/settings_store/probes.py` (probe by connection), `backend/app/schemas/asn.py`, `backend/app/api/error_handlers.py`, `backend/app/integrations/paperless/client.py`, `website/src/content/docs/integrations/paperless.md` and `de/…`
- Test: `backend/tests/unit/asn/test_series_validation.py`, `backend/tests/integration/api/test_asn_connections.py`, `backend/tests/integration/api/test_asn_series.py`

**Interfaces:**
- Consumes: Task 21 `PaperlessClient`, Task 22 models. Produces: `class PaperlessConnections` with `list() -> list[ConnectionView]` (the `default` connection first, then table rows; no token in any view), `client(connection_id: str) -> PaperlessClient`, `create/update/delete`, `probe(connection_id) -> ProbeOutcome` (outcomes of D61); `def validate_series(connection_id: str, candidate: SeriesIn, existing: Sequence[AsnSeries]) -> None` raising `SeriesInvalidError(code)`.
- Routes: `GET /api/v1/asn/connections` (print scope: id, name, prefix, probe state, series count); connection create/update/delete and `POST .../{connection}/probe` (admin scope); series list (print scope) and create/update/delete under `/api/v1/asn/connections/{connection}/series` (admin scope). Error codes (fixed texts): `asn_series_overlap` 422, `asn_marker_has_digits` 422, `asn_series_range_invalid` 422, `paperless_connection_in_use` 422 (connection with series or reservations, or the `default` connection), `paperless_connection_not_found` 404. Token sealed and URL-bound like the others (ADR 0049/0073): changing the address requires the token again.
- Behaviour: every connection has the implicit series `default` (no marker, range 1 to 99,999,999, padding from `asn_padding`), listed with `implicit: true`, not deletable while it is the only series.

- [ ] **Step 1: Write the failing tests:**
  - Validation: `test_marker_with_digit_refused` (`G3M` → `asn_marker_has_digits`), `test_marker_letters_only_up_to_eight`, `test_overlap_on_same_connection_refused` (also on edit, also touching ranges `1-100` and `100-200`), `test_same_range_on_different_connections_accepted`, `test_range_from_must_not_exceed_to`, `test_padding_bounds`, `test_editing_a_series_does_not_overlap_itself`.
  - Connections: `test_default_connection_listed_first_without_token`, `test_create_connection_seals_token_and_never_returns_it`, `test_token_never_in_response_logs_or_errors`, `test_changing_url_requires_token_again`, `test_probe_outcomes_connected_access_denied_not_reachable_error`, `test_probe_timeout_and_connect_error_map_to_not_reachable`, `test_connection_with_series_or_reservations_cannot_be_removed`, `test_default_connection_cannot_be_removed`, `test_series_and_connection_writes_are_admin_only_and_audited`, `test_write_db_error_leaves_state_unchanged`.
  - `test_each_connection_gets_its_own_client_with_its_own_token` (two fake Paperless hosts, each sees only its own token).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** `validate_series` as a pure function (range intersection per connection; marker regex `[A-Za-z]{0,8}`), the connection service on the secret box, and the routes. **Step 4: Run.** PASS. Counter-test: compare ranges across all connections; `test_same_range_on_different_connections_accepted` fails. Counter-test: drop the digit check; `test_marker_with_digit_refused` fails.
- [ ] **Step 5: Docs** `paperless.md` (en, de): several connections, one prefix per instance, series, marker and range rules, the label text, a worked example (`ASN-GEM-20107`). **Step 6:** regenerate `schema.gen.ts`; commit `feat(asn): Paperless connections and series (1.9.0 P4, #151)`.

---

### Task 24: ASN numbers API (counts, free ranges, stale list, mark lost, release)

**Files:**
- Create: `backend/app/api/routes/asn.py`, `backend/app/asn/service.py`, `backend/app/schemas/asn.py`
- Modify: `backend/app/main.py`, `backend/app/api/error_handlers.py` (fixed codes), `website/src/content/docs/using/asn-labels.md` (create) and `de/…`
- Test: `backend/tests/integration/api/test_asn_numbers.py`

**Interfaces:**
- Consumes: Tasks 21–23. Produces: `GET /api/v1/asn/numbers?connection=&series=&mode=fill_gaps|continue&count=` (print scope; counts and ranges are those of the series' range, the assigned set is read per connection) answering `AsnNumbers(counts: {assigned, printed, lost, free}, free_ranges: str, stale: list[StaleNumber(number, sheet_code, cell, days)])`; `POST /api/v1/asn/connections/{connection}/numbers/{number}/lost` (print scope; audited); `POST /api/v1/asn/connections/{connection}/numbers/{number}/release` with body `{"confirm_label_destroyed": true}` (print scope; audited); a stale reservation is one in `printed` not seen for `asn_stale_days`. Errors: `integration_lookup_failed` 502 (Paperless unreachable; fixed text), `asn_too_many_documents` 422, `asn_release_needs_confirmation` 422, `asn_number_not_found` 404, `asn_series_not_found` 404.

- [ ] **Step 1: Write the failing tests:** `test_counts_of_four_sets_for_one_series_range`, `test_counts_are_per_connection`, `test_free_list_for_each_mode`, `test_stale_list_shows_sheet_and_cell_after_days`, `test_mark_lost_removes_number_for_good`, `test_release_without_confirmation_is_422_asn_release_needs_confirmation`, `test_release_with_confirmation_frees_number_and_sets_released_confirmed`, `test_lost_and_release_write_audit_entries`, `test_paperless_down_is_502_fixed_text_and_nothing_changes`, `test_paperless_over_cap_is_422`, `test_read_and_inbox_scopes_refused`, `test_lost_and_release_network_and_db_error_paths_leave_state_unchanged`, `test_lost_number_never_in_later_free_list`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: skip the checkbox check in the API; the 422 test fails.
- [ ] **Step 5: Docs** `using/asn-labels.md` (en, de): the number sets, stale list, lost vs release. **Step 6:** regenerate `schema.gen.ts`; commit `feat(asn): numbers, mark lost and confirmed release (1.9.0 P4, #151)`.

---

### Task 25: ASN preview and job through the page-job machinery

**Files:**
- Create: `backend/app/asn/job.py`, `backend/app/asn/labels.py`
- Modify: `backend/app/api/routes/asn.py`, `backend/app/sheets/outcome.py` (settle ASN reservations in the same handler that settles cells), `backend/app/sheets/print_service.py` (cell source `paperless-asn`, ref = number), `backend/app/api/routes/info.py` (`FEATURES["asn"]`), `website/src/content/docs/using/asn-labels.md` and `de/…`
- Test: `backend/tests/integration/api/test_asn_job.py`, `backend/tests/unit/asn/test_asn_labels.py`, `backend/tests/unit/sheets/test_asn_outcome.py`

**Interfaces:**
- Consumes: Tasks 21–24, `SheetWriteLock`, `reserve_exact` (`sheets/reservation.py`), `SheetCellsOutcome`. Produces: `POST /api/v1/asn/preview` and `POST /api/v1/asn/jobs` (print scope; body `AsnJobRequest(connection: str, series: UUID, sheet_type: str, printer_id: UUID, mode: Literal["new","use_up"], sheet_id: UUID | None, count: int | None, complete: bool, number_mode: Literal["fill_gaps","continue"])`); `def asn_label(connection: ConnectionView, series: AsnSeries, number: int) -> LabelData` (QR payload and text are `asn_text(prefix, marker, number, padding)` of Task 22, so they start with the instance prefix; rendered locally); the job allocates numbers and inserts `pending` reservations in **one transaction under `SheetWriteLock`**, promotes to `printed` on `on_completed`, deletes on a definite "nothing printed" (`failed` before any page, `cancelled` before start), keeps `printed` for `unconfirmed`/partial.

- [ ] **Step 1: Write the failing tests:**
  - Behaviour (spec 14): `test_use_up_sheet_with_40_free_cells_prints_40_consecutive_free_numbers_and_marks_full`, `test_new_sheet_partly_50_prints_50_leaves_139_free_l4731rev`, `test_new_sheet_complete_prints_189`, `test_use_up_offers_only_asn_sheets_of_chosen_type`, `test_cells_carry_source_paperless_asn_and_the_number`, `test_printer_list_holds_page_printers_only`, `test_sheet_types_without_allow_qr_are_refused`.
  - Outcomes: `test_failed_before_any_page_leaves_numbers_free`, `test_cancelled_before_start_leaves_numbers_free`, `test_completed_job_records_numbers_with_sheet_and_cell`, `test_unconfirmed_job_keeps_all_numbers`, `test_partly_printed_job_keeps_all_numbers`, `test_number_later_in_paperless_counts_as_assigned_and_closes_reservation_as_seen`, `test_reservation_and_cell_outcome_come_from_the_same_handler`.
  - Concurrency/safety: `test_two_concurrent_jobs_never_share_a_number` (two simultaneous creates, disjoint sets), `test_changed_set_between_preview_and_job_returns_fresh_preview_not_renumbering`, `test_paperless_down_blocks_job_start_with_fixed_text`, `test_no_qr_is_fetched_from_an_external_service` (network guard), `test_asn_label_text_and_qr_are_instance_prefix_marker_and_padded_number`, `test_job_in_exhausted_series_fails_before_any_reservation_with_fixed_text`, `test_job_takes_numbers_only_inside_the_series_range`, `test_two_series_on_one_connection_do_not_share_a_number`, `test_same_integer_in_two_connections_is_reserved_independently`, `test_job_db_error_and_printer_error_paths_release_pending_numbers`.
  - `test_features_asn_true_when_paperless_connected_and_page_printer_exists`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** reusing `reserve_exact` for cell placement; label size scales the text to its length; numbers are fixed when the job is created. **Step 4: Run.** PASS. Counter-test: remove the lock around allocate-and-insert; the concurrency test fails.
- [ ] **Step 5: Hardware.** Print one L4731REV sheet partly (calibration applied); record in `print-feasibility.md`. V2 stays open until the calibration sheet decides it. **Step 6: Docs** `using/asn-labels.md`: the job. **Step 7:** regenerate `schema.gen.ts`; commit `feat(asn): ASN label job on numbered sheets (1.9.0 P4, #151)`.

---

### Task 26: ASN prefix check badge

**Files:**
- Modify: `backend/app/api/routes/asn.py`, `backend/app/schemas/asn.py`
- Test: `backend/tests/integration/api/test_asn_prefix_check.py`

**Interfaces:**
- Consumes: Task 20 outcome (3), Task 21 `barcode_prefix`. Produces: `GET /api/v1/asn/connections/{connection}/prefix-check` (print scope) answering `{configured: str, expected: str | None, state: "match" | "mismatch" | "cannot_be_checked"}`; `cannot_be_checked` is the answer when Paperless exposes no prefix.

- [ ] **Step 1: Write the failing tests:** `test_match`, `test_mismatch_names_both_values`, `test_cannot_be_checked_when_no_prefix_readable`, `test_paperless_down_is_502_fixed_text`, `test_requires_print_scope`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. **Step 5:** regenerate `schema.gen.ts`; commit `feat(asn): prefix check (1.9.0 P4, #151)`.

---

### Task 27: ASN frontend: job, numbers, label (P4-7a/b/c)

**Files:**
- Create: `frontend/src/features/asn/AsnJobPage.tsx`, `AsnNumbersPage.tsx`, `AsnLabelMap.tsx`, `api.ts`, `ReleaseDialog.tsx`
- Modify: `frontend/src/app/router.tsx`, navigation, `frontend/src/features/settings/integrations/tabs.ts` (Paperless gets a link to the ASN page; settings show prefix, padding, stale days)
- Test: `frontend/src/features/asn/AsnJobPage.test.tsx`, `AsnNumbersPage.test.tsx`, `frontend/e2e/asn.spec.ts`

**Interfaces:**
- Consumes: Tasks 24–26. Produces: job page with the series picker first (series with connection, range and next free number, a used-up range disabled with its reason; P4-7d `picker`), then page printers only, sheet type with `allow_qr`, use up / new, complete / partly with a count field, fill gaps / continue, preview that names numbers, count and end, prefix badge of the chosen connection, prefix, marker and padding read-only with link to Settings), numbers page (overview of the sets, stale list with "Mark lost" as the plain button and "Release" as the quiet one with the confirmation checkbox "I have destroyed the old label"), label page with the 7 × 27 sheet map.

- [ ] **Step 1: Load design skills;** open `p4-07d-asn-series.html` (`picker`) and `p4-07a-asn-job.html` (`new-partly` keyboard shot, `new-complete`, `use-up`, `continue`, `down`), `p4-07b-asn-numbers.html`, `p4-07c-asn-label.html`.
- [ ] **Step 2: Write the failing tests:** `the series picker shows connection, range and next free number`, `a used-up series is disabled with its reason`, `changing the series re-requests the preview and numbers`, `the preview names the numbers and where the job ends`, `use up lists only started ASN sheets of the chosen type`, `Release stays disabled until the checkbox is ticked`, `Mark lost needs no confirmation`, `Paperless down shows the calm message and disables Start`, `the count field and Start stay visible on 390x420 with the keyboard open` (e2e), `prefix badge states cannot be checked and asks for confirmation on first print`, `printer list shows page printers only`, `the numbers page filters by connection and series`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on a fake Paperless. PASS; screenshots 1280/390, light/dark, keyboard shot. **Step 6:** i18n; docs `using/asn-labels.md` (screens); commit `feat(frontend): Paperless ASN job and numbers pages (1.9.0 P4, #151)`.

---

### Task 28: Connections and series settings UI (P4-7d)

**Files:**
- Create: `frontend/src/features/settings/integrations/PaperlessConnections.tsx`, `SeriesTable.tsx`, `SeriesEditor.tsx`, `frontend/src/features/asn/seriesDraft.ts`
- Modify: `frontend/src/features/settings/integrations/ConnectionTab.tsx` (Paperless renders the connection list instead of the single form), `tabs.ts`, `frontend/src/features/settings/api.ts`
- Test: `frontend/src/features/settings/integrations/PaperlessConnections.test.tsx`, `frontend/src/features/asn/seriesDraft.test.ts`, `frontend/e2e/asn-series.spec.ts`

**Interfaces:**
- Consumes: Task 23 routes. Produces: connection list (name, prefix, probe badge, edit, test connection, add connection) with the series table under each connection (name, marker, range, digits, "Looks like" text) and the editor with client-side mirrors of the server rules (`validateSeries(candidate, existing): {marker?: string; range?: string}` in `seriesDraft.ts`; the server stays the authority); saves with the page's Save bar and takes part in the unsaved-changes guard; admin only.

- [ ] **Step 1: Load design skills;** open `p4-07d-asn-series.html` views `settings` and `editor`; the mockup needs the operator's approval before this task starts.
- [ ] **Step 2: Write the failing tests:** `seriesDraft: a marker with a digit is flagged`, `seriesDraft: an overlapping range on the same connection is flagged and names the other series`, `seriesDraft: the same range on another connection is fine`, `the connection list shows each connection with its own prefix and probe state`, `adding a connection seals the token field and never shows it again`, `changing the address demands the token again`, `Looks like shows the label text for the 107th number`, `the server error asn_series_overlap is shown on the range field`, `leaving with an unsaved series edit asks first`, `non-admins see no series settings`, `the series editor fields stay visible on 390x500 with the keyboard open` (e2e).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on fake Paperless instances (two hosts). PASS; screenshots 1280/390, light/dark, keyboard shot.
- [ ] **Step 6:** i18n; docs `paperless.md` (settings screens, en, de); commit `feat(frontend): Paperless connections and series settings (1.9.0 P4, #151)`.

---

### Task 29: Integrations index and README docs sweep for the new integrations

**Files:**
- Modify: `website/src/content/docs/integrations/index.md` and `de/…`, `README.md` (integration list, roadmap lines), `docs/learnings/print-feasibility.md` (confirm entries from Tasks 18 and 24)
- Test: `website/` link check (`pnpm --dir website check` or the repo's link-check command)

**Interfaces:**
- Consumes: all earlier docs. Produces: the integrations index lists Kept (read-only integration) and Paperless (ASN labels, not a lookup source); README feature list and 1.9.0 roadmap line match the shipped package.

- [ ] **Step 1: Write the check** `test_integration_index_lists_every_registered_integration` in `backend/tests/unit/test_docs_integrations_index.py`: for each name in `CAPABILITIES`, the en and de index pages mention it.
- [ ] **Step 2: Run.** Expected: FAIL for `kept` or `paperless` if the pages do not name them. **Step 3: Edit** the pages. **Step 4: Run.** PASS; run the website link check.
- [ ] **Step 5: Commit** `docs: integration index and README for P4 (1.9.0)`.

---

### Task 30: Package ADR reconciliation and issue closing

**Files:**
- Modify: `docs/decisions/README.md` (index consistency), the P4 PR description (table), issues #28, #244, #242, #236, #343, #173, #151
- Test: `backend/tests/unit/test_adr_rules.py` (existing guard, run unchanged)

**Interfaces:**
- Produces: the reconciliation table in the P4 PR (decision → source → ADR/register row), no missing record.

- [ ] **Step 1: Build the table** from the spec sections 5–10, the plan's ADR tasks and the maintainer rulings of 2026-12-15:

| Decision | Source | Record |
|---|---|---|
| Image proxy and cache, supersedes the 0046 image-proxy rejection | spec 7, 15 | ADR 0077, D68 (Task 2) |
| Aggregate search, partial results as data, `exact` as a list | spec 5.3 | ADR 0078, D69 (Task 7) |
| Person names hidden by default per integration | spec 6.2 | ADR 0079, D70 (Task 8) |
| Kept as read-only integration, three label kinds | spec 9 | ADR 0080, D71 (Task 17) |
| ASN number sets, uniqueness per Paperless connection, ASN-tagged sheets, lost vs release, Paperless non-lookup | spec 10 | ADR 0081, D72 (Task 22) |
| Paperless connections and ASN series, uniqueness per connection (operator decision 2026-12-15) | spec 10.7 | ADR 0081, D72 (Task 22) |
| Capability table as the single app list | spec 5.1 | covered by ADR 0081 (non-lookup integration) and guard test; confirm no separate ADR is needed |
| Details endpoint separate from `LookupResult` | spec 11, 17 | "none needed": an implementation choice, reason stated |
| Explicit print target into an ASN sheet refused (`sheet_reserved_for_asn`) | Task 22 | add to ADR 0081 before its merge, or "none needed" with the reason |
| `exact` list instead of a single hit | Task 7 | ADR 0078 |

- [ ] **Step 2: Check** every ADR is `Accepted`, no merged ADR text was edited (only the 0046 status header), index and register rows exist and match the table; run `pytest backend/tests/unit/test_adr_rules.py -v`. Expected: PASS.
- [ ] **Step 3: README and roadmap check:** the README feature list and roadmap name P4's seven issues as shipped; the milestone design's P7 list keeps #473, #437, #333 (spec header); fix any drift in the same commit.
- [ ] **Step 4: Issues.** For each of the seven issues tick every done box, then run the open-box count command from Global Constraints; it must print `0` before closing. Close with the closing checklist of the repo (docs updated, PR linked).
- [ ] **Step 5: Commit** `docs: P4 ADR reconciliation (1.9.0)` and post the table in the PR.

---

## Self-review notes (not tasks)

- Spec coverage: sections 5 (Tasks 1, 4–7), 6 (8, 9, 15), 7 (2, 3), 8 (10, 16), 9 (17–19), 10 (20–26), 11 (schema regeneration in every API task), 12 (11–16, 19, 26), 13 (Global Constraints and Review Focus), 14 (tests per task), 15 (ADRs in 2, 7, 8, 17, 22; reconciliation 28).
- Spec coverage adds section 10.7 (Tasks 21–23, 25, 27, 28). Spec gaps and decisions found while planning (also in the report): the plan keeps `exact` as a list; Paperless needs a static capability entry because it is not an `IntegrationPlugin`; the spec's 10.2 says "one row per number and prefix" while 10.4 said global uniqueness by integer (now per connection by 10.7; the plan uses one row per (connection, number) and reuses a `released` row); P2 stores one set of `integrations.paperless.*` keys per integration, so the plan keeps that set as the connection `default` and puts further connections in a table `paperless_connections` with a sealed token (the settings registry cannot hold a variable number of named secrets); the spec leaves open how a manual print into an ASN sheet behaves (the plan refuses it with `sheet_reserved_for_asn`); the Kept REST API shape is not named (spike in Task 17); #541 as pushed lacks the 409 mapping and pagination its text mentions; ADR rules have no partial supersede, so the 0046 header wording is the owner's.
