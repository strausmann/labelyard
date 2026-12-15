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
**Mockups:** `docs/designs/1.9.0/p4-01` … `p4-07c` (approved 2026-12-15) and `p4-07d` (series picker, connections and series settings; added after the operator decision of 2026-12-15, spec 10.7, needs its own approval before Tasks 30 and 31 start). UI tasks build to them.
**Builds on:** PR #541 (`fix/236-snipeit-location-codes`, to be merged into `milestone/1.9.0` before execution). Its final state has `LookupRefusedError(LookupFailedError)` (class attributes `status`, `code`, `message`, and `detail()`), `AmbiguousLookupError(LookupRefusedError)` (409 `app-lookup-ambiguous`, `candidates` of `LookupCandidate{id: int, name: str}`, at most `MAX_LOOKUP_CANDIDATES = 10`, plus `total`), `LookupTooBroadError(LookupRefusedError)` (422 `app-lookup-too-broad`), `SnipeITAmbiguousLocationError(AmbiguousLookupError)`, `SnipeITLocationSearchTruncatedError(LookupTooBroadError)`, and `_lookup_location_by_code` paging up to 20 x 100 rows; `routes/lookup.py::answered()` answers any `LookupRefusedError` as `HTTPException(exc.status, detail={error_code, error_message, error_detail})` with the candidates under `error_detail`. Task 10 reads the merged code first, builds on the structured fields (never on exception text, ADR 0068) and does not redo the resolve.

## Global Constraints

- Branch `feat/1.9.0-p4` off `milestone/1.9.0` (after #541 is merged); PR targets `milestone/1.9.0`. Execution starts only after the draft mockup PR #540 is merged.
- Decision labels: ADRs, register rows, code comments and this plan cite only the public register labels (`docs/decisions/register.md`, D68 onward for P4). The milestone-design labels D2, D10, D12, D19, D25 mean other decisions in the register; where needed they are written "milestone decision D10" (never a bare label in an ADR header or a code comment).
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
- Alembic: exactly one new revision in this package (Task 23; it holds `asn_reservations`, `asn_series`, `paperless_connections` and `sheets.asn`); `down_revision` is the head at execution time (`alembic heads`; P3's last is `20261213i4`).
- After every API change regenerate `frontend/src/api/schema.gen.ts` **and** `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`; CI runs `pnpm -C website check:openapi`) and commit both in the same task.
- New test directories get an `__init__.py` (`tests/unit/images`, `tests/unit/asn`); the locale files are `frontend/src/i18n/locales/{en,de}/messages.po`.
- Work bounds (ADR 0069): every fan-out, image fetch, location walk and Paperless read runs under one per-request deadline and a `lookup_gate()` slot, with a test per route.
- Counter-tests: one per regression test, and it must show **which layer fired** (distinct reasons, error codes or messages); a test that stays green when a neighbouring layer is the one removed is rewritten.
- Spikes (Tasks 5, 10, 18, 21) read the maintainer's systems read-only (GET), write no output file outside the scratchpad, and commit only invented fixtures.
- Ship gate: Task 33 (whole-branch review and the Codex/Copilot bot gate) runs before the milestone merge. The 6-phase security audit is not part of this package; it runs once at the 1.9.0 release (operator rule), with the image proxy and the web UI parts on its list.
- Route order: `GET /api/v1/lookup/search` is registered before `/{app}` in `api/routes/lookup.py`; all new routes appear in OpenAPI with fixed error codes and are covered by `test_route_auth_coverage_guardrail.py`.
- ADRs: next free is 0077 and register D68 (re-check open PRs and `docs/decisions/` before taking a number). Numbers are taken in task order: 0077/D68 capability table (Task 1), 0078/D69 image proxy (Task 2), 0079/D70 search (Task 7), 0080/D71 person names (Task 8), 0081/D72 Kept (Task 18), 0082/D73 ASN number sets (Task 23), 0083/D74 connections and series (Task 24), 0084/D75 ASN-tagged sheets (Task 25). The owner side (this builder, on the owner's decision) writes each ADR inside the task that implements it, from `docs/decisions/_template.md`, English, one decision (about one screen), with only `Supersedes`/`Related` relations (no ADR of the milestone is superseded or edited in this package), plus the README index row and `register.md` row; the guards are `tests/unit/test_adr_index.py` and `tests/unit/test_decision_register.py`.
- UI tasks load the design skills first: `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`; the abnahme check is `impeccable:impeccable`. Search fields and the ASN count field are checked with the on-screen keyboard open on 390 px viewports (short viewport, field and first hits/first result visible).
- Hardware results (place/thing labels) go into `docs/learnings/print-feasibility.md` after a real print.

## Review Focus

1. Search text that is a name but looks like an id (`12`, `#12`, `loc:abc`, `ASN00107`): exact match must not hide the text hits, and two recognising plugins give two exact hits (Task 7 `test_two_recognising_plugins_give_two_exact_hits`).
2. A person name with the switch off in search facts, group summaries, inbox snapshot, rule properties, logs and error texts (Task 8 canary guard `test_canary_never_appears_with_switch_off`).
3. An image path from a plugin or a redirect that leaves the configured host, `..`, an SVG with an image content type, and a decompression bomb (Task 2 SSRF and decode tests).
4. Two ASN jobs at once, and a job that ends `unconfirmed` or half printed: no number is reused and none is printed twice (Task 28 `test_two_concurrent_jobs_never_share_a_number`, `test_unconfirmed_job_keeps_all_numbers`); a marker with a digit or an overlapping range must never reach a printed label (Task 24 `test_marker_with_digit_refused`, `test_overlap_on_same_connection_refused`).
5. A location code that matches several locations or none, and one with thousands of assets or sub-locations: honest state, bounded walk, visible truncation (Task 10, Task 17).

---

### Task 1: Capability table, contract additions, `/info`, guard test and ADR 0077

**Files:**
- Create: `backend/app/integrations/capabilities.py`, `backend/app/images/__init__.py`, `backend/app/images/source.py`, `backend/tests/unit/integrations/test_capabilities.py`, `docs/decisions/0077-integrations-are-listed-in-one-capability-table.md`
- Modify: `backend/app/integrations/base.py`, `backend/app/schemas/lookup.py` (`LookupResult.app`, `LookupPage.app`, `LookupHit`), `backend/app/api/routes/lookup.py` (`AppLiteral`), `backend/app/api/routes/info.py` (`INTEGRATIONS`, `FEATURES`, `_integration_status`), `backend/app/schemas/info.py` (`InfoIntegration.name` literal, capability flags), `backend/app/settings_store/registry.py` (`INTEGRATIONS`), `backend/app/inbox/sources.py` (keys checked, not changed), `backend/app/integrations/README.md`, `docs/decisions/README.md`, `docs/decisions/register.md` (D68), `backend/tests/integration/api/test_info.py`
- Test: `backend/tests/unit/integrations/test_capabilities.py`, `backend/tests/integration/api/test_info.py`

**Interfaces:**
- Produces (`capabilities.py`): `@dataclass(frozen=True) class Capabilities: lookup: bool; search: bool; details: bool; asn: bool`; `CAPABILITIES: Mapping[str, Capabilities]` in registry order (`snipeit`, `grocy`, `spoolman`, `paperless`; `kept` joins in Task 18); `LOOKUP_APPS: tuple[str, ...]` (names with `lookup`); `def capabilities_of(name: str) -> Capabilities`.
- `AppLiteral` and the schema `Literal`s stay **static** `Literal["snipeit", "grocy", "spoolman"]` types (a `Literal` built at import time does not type-check); the guard test is the enforcement.
- Produces (`base.py`): `@runtime_checkable class DetailsPlugin(Protocol): async def details(self, identifier: str) -> ItemDetails`; `ImagePlugin(Protocol): async def image(self, identifier: str) -> ImageSource | None` and the **optional** `def image_target(self) -> ImageTarget | None` (the public accessor the image service uses; built by the same code that builds the plugin's own requests, so the auth of Snipe-IT, Grocy and Kept is honoured; `None` for a plugin that never fetches, Spoolman, whose `image()` returns `Generated` only; a `None` target means the service never fetches for that plugin); `RecognisingPlugin(Protocol): def recognises(self, identifier: str) -> bool` and `def canonical_id(self, identifier: str) -> str | None` (cheap, no network; `canonical_id` is the form the plugin's own `LookupHit.id` takes, for example `12` for `#12`, `loc:12`; `recognises` is `canonical_id(...) is not None`).
- Produces (`schemas/lookup.py`): `FactKind = Literal["text","badge","date","money","quantity"]`; `Fact(key: str, label: str, value: str | None, kind: FactKind, currency: str | None = None, person: bool = False)`; `ItemDetails(title: str, kind: str, fields: list[Fact], image: bool, restricted: list[str])`; `LookupHit` gains `kind: str | None`, `facts: list[Fact]` (default empty), `image: bool` (default false).
- Produces (`images/source.py`): `@dataclass(frozen=True) class ImageTarget: base_url: str; base_key: str; auth_headers: Callable[[], Mapping[str, str]]` with `repr` showing only `base_url` (`base_key` is a one-way hash of base address plus the credential identity, for the cache; the header callable is called per request and its result is never stored, logged or returned); `@dataclass(frozen=True) class UpstreamImage: path: str`; `@dataclass(frozen=True) class Generated: png: bytes`; `ImageSource = UpstreamImage | Generated`.
- `/info`: `InfoIntegration.name` literal gains `paperless` (and `kept` in Task 18); each entry carries the four flags. `configured` for a registered plugin stays `plugin.is_configured()`; for `paperless` (not a plugin) it is true when the default connection has an address and token in the settings store. `FEATURES` stops being a module constant: `async def compute_features(request) -> dict[str, bool]` builds it per request (`asn` is false until Task 28 fills it).

- [ ] **Step 1: Write the failing tests** in `test_capabilities.py` and `test_image_target.py` (the new `tests/unit/integrations/` files need no new package: the directory has `__init__.py`):
  - `test_image_target_carries_each_auth_mode` (parametrised: Snipe-IT bearer, Grocy key, Kept token: `auth_headers()` yields exactly what the plugin's own request sends), `test_none_target_never_triggers_a_fetch` (Spoolman: the image service serves its `Generated` image with the fetch function replaced by one that fails the test if called), `test_image_target_repr_and_logs_never_contain_secrets` (repr, `str`, caplog of a failing call), `test_base_key_changes_with_address_and_with_credential_identity`, `test_target_of_an_unconfigured_plugin_raises_not_configured`.
  - `test_flags_match_plugin_protocols`: for each registered plugin, `CAPABILITIES[name].search == isinstance(p, SearchablePlugin)` and `.details == isinstance(p, DetailsPlugin)`.
  - `test_hardcoded_app_lists_agree_with_capabilities`: `get_args(AppLiteral)`, the `Literal` of `LookupResult.app` and `LookupPage.app` equal `LOOKUP_APPS`; `info.INTEGRATIONS == tuple(CAPABILITIES)`; `settings_store.registry.INTEGRATIONS == tuple(CAPABILITIES)`; `RULE_SOURCES` keys are a subset of `LOOKUP_APPS`; `get_args(InfoIntegration.name)` equals `tuple(CAPABILITIES)`.
  - `test_paperless_is_asn_only`: `CAPABILITIES["paperless"] == Capabilities(lookup=False, search=False, details=False, asn=True)` and `"paperless" not in LOOKUP_APPS`.
  - `test_info_reports_capabilities_and_paperless_configured_from_settings`: `/api/v1/info` entries carry the four flags; `searchable` still present; `paperless.configured` is false without address and token, true with both.
  - `test_features_are_computed_per_request`: two requests with different settings give different `features`.
  - `test_lookup_hit_defaults_keep_spool_rows_valid`: a `LookupHit` built with the old fields only validates with `facts == []`, `image is False`.
  - `test_canonical_id_forms`: a fake plugin's `canonical_id("#12") == "12"`; `recognises("#12")` is true and `recognises("zzz zzz")` false.
- [ ] **Step 2: Run** `pytest backend/tests/unit/integrations/test_capabilities.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run** the tests plus `test_info.py` (existing assertions about three integrations are updated to the capability table, see Task 11). Expected: PASS. Counter-test (the failing layer is named by the test): add a name to `INTEGRATIONS` in `info.py` by hand; `test_hardcoded_app_lists_agree_with_capabilities` fails on the `info.INTEGRATIONS` assertion only. Second counter: mark a plugin `search=True` in the table without the method; `test_flags_match_plugin_protocols` fails. Third counter: let the service call `fetch_image` for a `Generated` source; `test_none_target_never_triggers_a_fetch` fails.
- [ ] **Step 5: ADR 0077** (owner side, English, `_template.md`): one decision, "integrations are listed in one capability table"; `Related: 0074`; no Supersedes; labels D68; Rejected: derive lists from entry points at import time (types cannot follow), per-list hard-coding (drifts). Index row and `register.md` row D68. Cite no bare milestone labels.
- [ ] **Step 6: Docs.** Extend `backend/app/integrations/README.md` (capability row, optional protocols, `recognises`/`canonical_id`).
- [ ] **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(integrations): capability table and facts contract (1.9.0 P4)` with the explicit paths.

---

---

### Task 2: Image fetch and validation core (no cache, no route) and ADR 0078

**Files:**
- Create: `backend/app/images/fetch.py`, `backend/app/images/encode.py`, `backend/app/images/errors.py`, `backend/app/images/pinned.py`, `backend/tests/unit/images/__init__.py`, `docs/decisions/0078-integration-images-go-through-a-hub-proxy.md`
- Modify: `docs/decisions/README.md` (index row), `docs/decisions/register.md` (D69). **ADR 0046 is not touched.**
- Test: `backend/tests/unit/images/test_fetch.py`, `backend/tests/unit/images/test_encode.py`, `backend/tests/unit/images/test_pinned.py`

**Interfaces:**
- Produces (`errors.py`): `class ImageRefusedReason(StrEnum)`: `bad_path`, `foreign_redirect`, `too_many_redirects`, `private_address`, `bad_content_type`, `bad_magic`, `svg`, `too_large`, `too_many_pixels`, `decode_failed`; `class ImageError(Exception)` with fixed `code` in {`item_image_not_found`, `image_refused`, `image_upstream_failed`}; `class ImageRefused(ImageError)` with `reason: ImageRefusedReason` (internal; the response text stays fixed and never carries the reason, address, path or answer, ADR 0068).
- Produces (`pinned.py`): `async def validated_address(host: str, *, base_host_is_private: bool, resolver: Resolver) -> str` (resolve once, judge every answer, IPv4-mapped IPv6 judged by the IPv4 inside); `class PinnedTransport(httpx.AsyncBaseTransport)` that connects to the validated address and keeps the original host for the `Host` header and the TLS server name.
- Produces (`fetch.py`): `async def fetch_image(target: ImageTarget, path: str, *, resolver: Resolver = system_resolver, etag: str | None = None) -> FetchedImage | NotModified` (headers come from `target.auth_headers()` per request; the client is built with `trust_env=False` so an `HTTP(S)_PROXY` in the environment cannot bypass the pinned address); `@dataclass(frozen=True) class FetchedImage: data: bytes; content_type: str; etag: str | None; last_modified: str | None`; `class NotModified`. Requests send `Accept-Encoding: identity`.
- Produces (`encode.py`): `def reencode(data: bytes, size: Literal["thumb","detail"]) -> EncodedImage` (`EncodedImage(data: bytes, content_type: str)`); the rule, stated once: the output is WebP (quality 80), or PNG when the source has an alpha channel; long edge 160 (thumb) or 640 (detail); the content type is the hub-produced one, not the source's.
- Constants: `MAX_BYTES = 5 * 1024 * 1024`, `MAX_PIXELS = 40_000_000`, connect/read timeout 5 s, total 10 s, redirects at most 2.

- [ ] **Step 1: Write the failing tests** (respx, invented hosts). Each refusal test asserts `exc.reason` (the layer that fired), never just "some error":
  - Path: `test_absolute_url_path_refused` (`bad_path`), `test_dotdot_path_refused` (`bad_path`), `test_scheme_authority_fragment_refused` (`bad_path`), `test_path_is_joined_to_sealed_base` (request goes to `https://snipe.example.invalid/uploads/a.jpg`).
  - Redirects: `test_cross_host_redirect_refused` (`foreign_redirect`), `test_same_host_redirect_followed_up_to_two`, `test_third_redirect_refused` (`too_many_redirects`), `test_redirect_hop_target_is_validated_like_the_first_request`.
  - Address policy: `test_private_dns_answer_refused_when_base_is_public` (`private_address`), `test_ipv4_mapped_ipv6_loopback_refused` (`::ffff:127.0.0.1`, `private_address`), `test_loopback_allowed_when_base_is_loopback`, `test_rebinding_second_dns_answer_is_never_used` (resolver answers public, then private on a second call; assert the connection target is the first validated address and the resolver was called once), `test_connection_keeps_host_header_and_tls_server_name`, `test_environment_proxy_is_ignored` (an `HTTPS_PROXY` set in the environment: the request still goes to the pinned address).
  - Limits, one layer each: `test_size_cap_aborts_stream_early` (`too_large`; bytes read < cap + one chunk), `test_content_type_not_image_refused` (`bad_content_type`, body is a valid JPEG), `test_magic_mismatch_refused` (`bad_magic`, content type says png, bytes are JPEG), `test_svg_refused` (`svg`, content type `image/svg+xml` and body `<svg`), `test_svg_with_image_png_type_refused_by_magic` (`bad_magic`), `test_pixel_cap_refused_before_decode` (`too_many_pixels`; an image of 40 Mpx + 1 declared size, a spy asserts `Image.load` was not called), `test_decode_failure_refused` (`decode_failed`), `test_encoded_body_larger_than_cap_after_identity_refused` (`too_large`; no `Content-Encoding` accepted).
  - Upstream: `test_timeout_maps_to_image_upstream_failed`, `test_network_error_maps_to_image_upstream_failed`, `test_upstream_404_maps_to_item_image_not_found`, `test_upstream_5xx_maps_to_image_upstream_failed`, `test_etag_304_returns_not_modified`.
  - Output: `test_reencode_is_hub_produced_and_bounded` (long edge <= 160 / 640, bytes differ from the input, EXIF removed), `test_reencode_applies_exif_orientation_before_stripping`, `test_error_text_never_contains_address_path_or_answer`.
- [ ] **Step 2: Run** `pytest backend/tests/unit/images -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `fetch_image` and `reencode` per spec 7: resolve once and pin; redirects handled by hand (not by httpx) with each hop validated; stream with early abort; magic check JPEG `FFD8FF`, PNG `89504E47`, WebP `RIFF....WEBP`; the pixel cap compares `Image.open(...).size` before `load()` (Pillow's `MAX_IMAGE_PIXELS` only warns at its value and raises at twice of it); `ImageOps.exif_transpose` before re-encoding.
- [ ] **Step 4: Run** the tests. Expected: PASS. One counter-test per row, each failing for its own reason: disable the host comparison in the redirect rule (`test_cross_host_redirect_refused` fails, the other limit tests stay green); remove the magic check (`test_magic_mismatch_refused` fails, `test_svg_refused` stays green because the content-type layer fires); remove the content-type check (only `test_content_type_not_image_refused` fails); remove the SVG check (only `test_svg_refused` fails); raise the pixel cap to the 2x warning level (`test_pixel_cap_refused_before_decode` fails); resolve twice (`test_rebinding_second_dns_answer_is_never_used` fails); drop `identity` (the encoded-size test fails); build the client with `trust_env=True` (`test_environment_proxy_is_ignored` fails).
- [ ] **Step 5: ADR 0078** (owner side): one decision, "integration images reach the browser only through a hub proxy"; decisions 1-6 of the spec's draft (section 15) plus the pinned connection; **no Supersedes line**; `Related: 0046, 0074, 0033, 0068, 0069`; Context: ADR 0046 had listed "a tile grid with pictures and an image proxy" as never built, and the need arose in P4 (search hits and the item page); `Decision labels: D69`; Enforced by the SSRF and cache tests of Tasks 2 and 3. Index row and register row D69. Check afterwards: `git diff origin/milestone/1.9.0 -- docs/decisions/0046-*` is empty.
- [ ] **Step 6: Commit** `feat(images): fetch and validate integration images (1.9.0 P4, #28)`; ADR files in the same commit.

---

---

### Task 3: Image cache, route, purge and the Spoolman swatch source

**Files:**
- Create: `backend/app/images/cache.py`, `backend/app/images/service.py`, `backend/app/api/routes/lookup_image.py`, `backend/tests/unit/integrations/test_spoolman_image.py`
- Modify: `backend/app/config.py` (`image_cache_dir: str = "/data/image-cache"`), `backend/.env.example` and `examples/.env.example` (the new field; `test_config_env_fields.py` and `test_env_example_matches_settings.py` follow), `backend/app/main.py` (router; the directory is created under the non-root user; `/data` is already `chown hub:hub` in `backend/Dockerfile`, no Dockerfile change unless the check shows otherwise), `backend/app/settings_store/registry.py`, `backend/app/integrations/spoolman/plugin.py`, `backend/app/integrations/spoolman/swatch.py` (reuse), `backend/app/integrations/live_config.py` (address/token change hook), `website/src/content/docs/integrations/spoolman.mdx` and `de/…`, `website/src/content/docs/admin/image-cache.md` and `de/…`
- Test: `backend/tests/unit/images/test_cache.py`, `backend/tests/integration/api/test_lookup_image.py`, `backend/tests/unit/integrations/test_spoolman_image.py`, `backend/tests/unit/api/test_route_auth_coverage_guardrail.py` (existing guard must stay green)

**Interfaces:**
- Consumes: Task 2 `fetch_image`, `reencode`; Task 1 `ImagePlugin.image()`, `ImagePlugin.image_target()` (base address, auth headers, `base_key` for the cache key), `ImageSource`.
- Produces: `class ImageCache(root: Path, budget_bytes, ttl, share_percent)` with `get(app, id, size) -> CachedImage | None`, `put(app, id, size, data, content_type, etag, base_key)`, `purge(app)`, `evict()`; file path `<image_cache_dir>/<app>/<sha256(id)[:32]>-<size>.<ext>`; `class ImageService` with `async def image(app: str, identifier: str, size: Literal["thumb","detail"]) -> ServedImage` (single flight per (app,id,size); at most 4 concurrent upstream fetches per integration, each under `lookup_gate()`, ADR 0069; negative answer cached 10 min).
- Route: `GET /api/v1/lookup/{app}/{entity_id}/image?size=thumb|detail` (read scope); `DELETE /api/v1/lookup/{app}/image-cache` (admin). Settings: `images.cache_budget_mib` (int, default 200), `images.cache_ttl_days` (int, default 7), `images.cache_share_percent` (int 10-100, default 50: the most one integration may hold of the budget).
- Spoolman: `SpoolmanPlugin.image(identifier) -> Generated` drawn from `filament.color_hex` via `swatch.py` (multi-colour: first colour).
- The settings hook `StoreBoundPlugin._on_settings_changed` is synchronous: a changed address or token **schedules** the purge of that integration's files on the running loop (not awaited inline).

- [ ] **Step 1: Write the failing tests** (`tests/unit/images/__init__.py` exists from Task 2):
  - Cache: `test_second_request_served_from_cache`, `test_etag_revalidation_304_keeps_copy`, `test_budget_eviction_is_lru`, `test_per_integration_share_caps_one_integration`, `test_ttl_expires_untouched_entry`, `test_id_is_hashed_in_file_name` (id `../../etc/x` never forms a path), `test_cache_cleared_when_base_address_changes`, `test_cache_cleared_when_token_changes`, `test_negative_answer_cached_ten_minutes`, `test_single_flight_one_upstream_call_for_ten_requests`, `test_parallel_upstream_fetches_bounded_to_four_per_integration`, `test_cache_dir_is_created_with_owner_only_rights`, `test_cache_write_failure_still_serves_image` (disk-full error path), `test_purge_disk_error_is_reported_and_leaves_other_files` (purge error path), `test_settings_hook_schedules_purge_without_blocking`.
  - Route: `test_image_requires_read_scope`, `test_inbox_scope_key_refused` (403), `test_purge_requires_admin`, `test_headers` (`Cache-Control: private, max-age=3600`, `ETag`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`, `Content-Disposition: inline`), `test_missing_image_is_404_item_image_not_found`, `test_refused_image_is_a_fixed_text_not_the_reason`, `test_upstream_error_is_502_fixed_text`, `test_no_token_address_or_upstream_text_in_response_or_logs` (caplog), `test_unknown_size_is_422`, `test_plugin_without_image_is_404`, `test_image_counts_as_one_request_of_its_caller`.
  - Spoolman: `test_swatch_is_valid_png_matching_color_hex`, `test_spool_without_color_has_no_image`.
- [ ] **Step 2: Run** the files. Expected: FAIL.
- [ ] **Step 3: Implement** per spec 7 (cache keyed to the integration base address; route owns the error mapping to fixed messages).
- [ ] **Step 4: Run.** Expected: PASS. Counter-tests, one per row: store the raw id in the file name (`test_id_is_hashed_in_file_name` fails); skip the base-address key (`test_cache_cleared_when_base_address_changes` fails); drop the share cap (the share test fails, the budget test stays green); serve without the scope dependency (`test_image_requires_read_scope` and the guard fail); call the purge inline in the hook (`test_settings_hook_schedules_purge_without_blocking` fails); allow five parallel fetches (the bound test fails).
- [ ] **Step 5: Docs.** `spoolman.mdx` (en, de): the spool picture is a colour swatch drawn by the hub; new `website/src/content/docs/admin/image-cache.md` (en, de): what is cached, budget, share, TTL, purge, the cache needs a writable volume; add both to the sidebar config the repo uses.
- [ ] **Step 6:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(images): cache, image route and Spoolman swatch (1.9.0 P4, #28)`.

---

---

### Task 4: Snipe-IT search, facts, image source and `recognises`

**Files:**
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/integrations/capabilities.py`, `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_search.py`

**Interfaces:**
- Consumes: Task 1 contract (`canonical_id`, `ImagePlugin`); PR #541 `LOCATION_PREFIX`.
- Produces: `SnipeITPlugin.search(query, *, offset, limit) -> SearchHits` (assets via `GET /api/v1/hardware?search=<q>&limit=&offset=&sort=updated_at&order=desc`, then locations via `GET /api/v1/locations?search=<q>&limit=` when `offset == 0`; hit `kind` `asset` or `location`; `total` = upstream `total` of assets plus locations found); `recognises`/`canonical_id(identifier)` (`loc:` prefix, asset-tag charset `_ASSET_TAG`, digits; the canonical form is the id of this plugin's hits); `image(identifier) -> UpstreamImage | None`: Snipe-IT writes the `image` field as an absolute URL built from its own public address, so the value is accepted when it lies under the configured base address **or** under `integrations.snipeit.web_url` (same scheme, host and port), and only its path is re-joined to the internal base address; any other host gives `None`; an empty value gives `None`. Asset facts: `tag`, `model`, `serial`, `status` (badge), `location`; location facts: `code`, `parent`, `asset_count`. `CAPABILITIES["snipeit"]` gets `search=True, details=False` (details in Task 8).

- [ ] **Step 1: Write the failing tests** (respx, invented payloads):
  - `test_search_passes_query_limit_offset`, `test_hits_carry_kind_and_decision_facts`, `test_asset_without_image_has_image_false`, `test_locations_added_on_first_page_only`, `test_total_counts_upstream_not_slice`, `test_text_bounded_like_label_text` (ADR 0070), `test_recognises_tag_id_and_loc_prefix_without_network`.
  - Error paths: `test_search_upstream_401_403_429_500_map_to_lookup_failed`, `test_search_timeout_and_connect_error_map_to_lookup_failed`, `test_malformed_rows_are_skipped_not_crash`, `test_query_not_echoed_in_error`.
  - Images: `test_image_under_web_url_is_rejoined_to_the_internal_base` (web_url differs from the base address; the path is re-joined to the base), `test_image_under_base_url_accepted`, `test_image_on_another_host_is_none_and_never_fetched`, `test_image_relative_path_with_dotdot_is_none`.
  - `test_search_issues_only_get_requests` (fake upstream fails on non-GET).
- [ ] **Step 2: Run** `pytest backend/tests/unit/integrations/test_snipeit_search.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the methods above following the spoolman plugin's bounded-read and fixed-error pattern; image path reduction rejects any value that is not under the configured base.
- [ ] **Step 4: Run.** Expected: PASS. Counter-tests: drop the host check in `image` (`test_image_on_another_host_is_none_and_never_fetched` fails alone); only accept the base address and not `web_url` (`test_image_under_web_url_is_rejoined_to_the_internal_base` fails alone); send the query unquoted (the test with `&`/`=` in the query fails).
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
- [ ] **Step 5: Commit** `feat(spoolman): hit facts for recognising a spool (1.9.0 P4, #242)`. (User docs for the spool list ride on Task 13.)

---

### Task 7: Aggregating search endpoint and ADR

**Files:**
- Create: `backend/app/services/search_service.py`, `docs/decisions/0079-search-across-integrations-answers-partial-results.md`
- Modify: `backend/app/api/routes/lookup.py` (route before `/{app}`), `backend/app/schemas/lookup.py`, `docs/decisions/README.md`, `docs/decisions/register.md` (D70), `website/src/content/docs/using/search.md` (create if absent) and `de/…`
- Test: `backend/tests/unit/services/test_search_service.py`, `backend/tests/integration/api/test_lookup_search_all.py`

**Interfaces:**
- Consumes: Task 1 contract (`canonical_id`), Tasks 4–6 plugins, `services/lookup_gate.py` (`lookup_gate()`, ADR 0069).
- Produces: `GET /api/v1/lookup/search?q=&limit=` (read scope; `q` length 2–200; `limit` 1–20, default 5) answering `AggregateSearch(query_is_exact_id: bool, exact: list[LookupHit], groups: list[SearchGroup])`; `SearchGroup(app, display_name, total, hits, status)` with `status` in {`ok`,`unreachable`,`timeout`,`error`}; `async def search_all(query: str, limit: int, *, deadlines: SearchDeadlines = SearchDeadlines(overall=8.0, per_integration=5.0)) -> AggregateSearch` (the deadlines are injectable so tests do not sleep 5 to 8 s). `exact` is a list so several recognising plugins give several exact hits (the spec header is corrected accordingly). All integrations run in parallel (`asyncio.TaskGroup`, bounded to the number of searchable configured plugins); each plugin call takes a slot of `lookup_gate()`; the whole aggregate counts as **one** request of its caller. The exact hit of a recognising plugin is the plugin's own search row when its search returned the id `canonical_id(identifier)`, else a hit built from `lookup` (`hit_from_label(app, canonical_id, label)`: name, url, no facts, `image=False`); the group's row with the same `id` is removed. The per-integration route keeps listing everything for a blank `q` (the item list needs it); only the aggregate takes 2 characters at least (the ADR notes this deviation from the spec's test wording).

- [ ] **Step 1: Write the failing tests:**
  - `test_fan_out_runs_in_parallel` (three fake plugins each sleeping 0.2 s finish in < 0.5 s), `test_each_plugin_call_takes_a_gate_slot`, `test_aggregate_counts_as_one_request`, `test_unconfigured_integration_is_absent`, `test_slow_integration_is_timeout_group_others_still_answer`, `test_failing_integration_is_group_with_fixed_status`, `test_all_failing_is_still_200_with_all_groups_failed`, `test_overall_deadline_returns_partial_groups`.
  - `test_exact_id_is_exact_and_removed_from_group` (`#12` against a group row with id `12`), `test_exact_hit_prefers_the_search_row_for_that_id`, `test_exact_hit_built_from_lookup_when_search_lacks_it`, `test_two_recognising_plugins_give_two_exact_hits`, `test_exact_integration_group_listed_first_then_registry_order`, `test_total_is_upstream_total_not_slice`.
  - API: `test_requires_read_scope`, `test_inbox_scope_refused`, `test_query_under_two_chars_is_422`, `test_query_not_in_any_body_or_log` (assert on 200 and error bodies and caplog), `test_blank_query_on_the_per_integration_route_still_lists_everything`, `test_status_strings_are_fixed`, `test_route_is_not_shadowed_by_app_route` (`/lookup/search` is not parsed as app `search`).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** per spec 5.3; each group call runs under `asyncio.timeout(deadlines.per_integration)`; an unexpected exception maps to `error` with a fixed text and a log line carrying query length only.
- [ ] **Step 4: Run.** Expected: PASS. Counter-tests (one per row): remove the per-integration timeout (`test_slow_integration_is_timeout_group_others_still_answer` fails); run the plugins one after another (`test_fan_out_runs_in_parallel` fails); drop `canonical_id` matching so `#12` stays in its group (`test_exact_id_is_exact_and_removed_from_group` fails alone); drop the 2-character minimum (`test_query_under_two_chars_is_422` fails).
- [ ] **Step 5: ADR 0079**: one decision, search across integrations answers partial results as data; `Related: 0074` (it adds search to more apps and changes no rule of 0074); the aggregate endpoint, per-integration deadlines, exact match first, `exact` as a list, the 2-character minimum on the aggregate only. D70. Index and register rows.
- [ ] **Step 6: Docs** `using/search.md` (en, de): one search across apps, partial results, what "Show all" does. **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(lookup): search across integrations (1.9.0 P4, #343)`.

---

### Task 8: Item details endpoint, the person switch and the canary guard (Snipe-IT first)

**Files:**
- Create: `backend/app/integrations/details.py` (shared builders), `docs/decisions/0080-person-names-are-hidden-by-default.md`
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/settings_store/registry.py`, `backend/app/api/routes/lookup.py`, `backend/app/schemas/lookup.py`, `backend/app/integrations/capabilities.py`, `docs/decisions/README.md`, `docs/decisions/register.md` (D71), `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_details.py`, `backend/tests/integration/api/test_person_names_guard.py`

**Interfaces:**
- Produces: `GET /api/v1/lookup/{app}/{entity_id}/details` (read scope) answering `ItemDetails`; `SnipeITPlugin.details(identifier) -> ItemDetails` with the fields of spec 6.1 (asset: tag, name, model, manufacturer, serial, category, status badge, assigned_to (`person=True`), location, default_location, company, supplier, purchase_date, purchase_cost (money + `currency`), last_audit, next_audit; location: name, code, parent, address, asset_count); setting `integrations.snipeit.show_person_names` (bool, default false, admin-only); registry helper `person_switch_key(app) -> str | None`; `details.py: def build_fields(rows: Sequence[RawField], *, show_person: bool) -> tuple[list[Fact], list[str]]` (drops empty values, masks person rows: `value=None`, key appended to `restricted`).
- Guard helper: `PERSON_FACT_APPS: frozenset[str]` computed from plugin `person_fact_keys`; `GUARDED_DTOS`: a list in the guard module of `(name, builder)` pairs that every later task adding a DTO with upstream data appends to (Task 10 location rows, Task 18 Kept rows); `test_every_lookup_dto_is_registered_with_the_guard` fails when a response model of the lookup routes is missing from the list.

- [ ] **Step 1: Write the failing tests:**
  - Mapping: `test_asset_fields_in_fixed_order`, `test_missing_fields_omitted_never_none_text`, `test_money_and_date_are_typed_values_not_formatted`, `test_location_fields`, `test_base_address_and_key_never_in_details`.
  - Switch: `test_assigned_to_masked_when_switch_off` (`value is None`, `restricted == ["assigned_to"]`), `test_assigned_to_present_when_switch_on`, `test_status_stays_when_switch_off`, `test_switch_is_admin_only_setting`, `test_switch_defaults_false`.
  - Errors: `test_details_404_401_500_timeout_map_to_fixed_errors`, `test_details_issues_only_get_requests`.
  - Guard (`test_person_names_guard.py`): `test_canary_never_appears_with_switch_off` builds every DTO of every integration in `PERSON_FACT_APPS` (details, search hits and group facts, inbox snapshot via `lookup_snapshot`, rule properties, webhook call log projection) from a fixture carrying the name `Zed Canary` and asserts it appears in no response, caplog output or exception text; `test_person_fact_without_switch_fails` (a fake plugin returning `person=True` with no switch key makes the guard fail), `test_every_lookup_dto_is_registered_with_the_guard`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** the setting, the builder and Snipe-IT mapping; the person value is read from the upstream payload only inside the branch where `show_person` is true.
- [ ] **Step 4: Run.** Expected: PASS. Counter-test: copy the person value before the switch check; both canary tests fail.
- [ ] **Step 5: ADR 0080**: one decision, person names are hidden unless an admin switches them on per integration (settles the milestone-design decision D10, #244); setting, plugin-projection enforcement point, masked row, only integrations declaring a person field, not retroactive. `Related: 0049, 0070`. Register D71. Code comments cite "milestone decision D10", never the bare label.
- [ ] **Step 6: Docs** `snipe-it.md` (en, de): "Item details" panel text, default off, what is shown. **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(lookup): item details and hidden person names (1.9.0 P4, #244)`.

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

### Task 10: Snipe-IT location assets endpoint and honest outcomes (on top of PR #541)

**Files:**
- Modify: `backend/app/integrations/snipeit/plugin.py`, `backend/app/api/routes/lookup.py`, `backend/app/schemas/lookup.py`, `backend/app/services/lookup_service.py`, `backend/tests/integration/api/test_person_names_guard.py` (extend `GUARDED_DTOS`), `website/src/content/docs/integrations/snipe-it.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_snipeit_location_assets.py`, `backend/tests/integration/api/test_lookup_location_assets.py`

**Interfaces:**
- Consumes (from #541's final state, to be merged before this task; **#541 merges first and adds the structured candidates and its own truncation code (the maintainer's ruling); Step 1 only verifies the merged names and corrects them here, nothing else**): `LookupRefusedError(LookupFailedError)` and `AmbiguousLookupError(LookupRefusedError)` in `services/errors.py` carrying **structured candidates** (`candidates: tuple[LookupCandidate{id: int, name: str}, ...]`, at most 10, and `total: int`), answered 409 `app-lookup-ambiguous` with the candidates under `error_detail`; `SnipeITAmbiguousLocationError(AmbiguousLookupError)`; `LookupTooBroadError(LookupRefusedError)` and `SnipeITLocationSearchTruncatedError(LookupTooBroadError)`, answered 422 `app-lookup-too-broad`; the mapping is the class attributes plus `answered()` in `routes/lookup.py` (no `error_handlers.py` change); `SnipeITPlugin._lookup_location_by_code(value, code) -> LabelData` with its paging (100 rows, at most 20 pages) and duplicate detection. #541's frontend handling (`ItemView.tsx`, `inbox/errors.ts`, `sheets/print/errors.ts`, locales) stays; Task 17 builds on it and does not duplicate it. Exception **text** is never relayed (ADR 0068); the route reads only the structured fields.
- Produces: `SnipeITPlugin.resolve_location(code_or_id: str) -> ResolvedLocation` (`ResolvedLocation(id: int, row: Mapping[str, Any], base: str)`; the one accessor that both the label lookup and the asset list use, so the code search runs once. It is an **extract** of #541's `_lookup_location_by_code`: the paging loop and the duplicate detection move into `resolve_location` unchanged, and `_lookup_location_by_code` becomes a thin wrapper that returns `_location_label(resolved.row, value, resolved.base)`. Task 10 must **not** write a second code search, and every #541 test stays unchanged and green); `SnipeITPlugin.location_assets(code_or_id: str, *, offset: int, limit: int, include_sublocations: bool) -> LocationAssets` where `LocationAssets(location: LookupHit, sublocations: list[LookupHit], hits: list[LookupHit], total: int, truncated: bool)`; route `GET /api/v1/lookup/snipeit/loc/{id}/assets?page=&page_size=&include_sublocations=` (read scope; one deadline and `lookup_gate()` slot per request, ADR 0069). Bounds: 200 child locations, 1000 assets per request. Outcomes: `location_not_found` (404, fixed text, no echo of the code), the 409 `app-lookup-ambiguous` with the structured candidates, the truncated-search code of #541, `integration_not_configured` (503), `integration_lookup_failed` (502).
- Sub-locations: settled by a short spike in Step 2 (read-only against the maintainer's Snipe-IT; invented fixtures only): whether the location row's `parent` and `GET /api/v1/locations?parent_id=` give the real hierarchy; the walk uses the hierarchy when it exists and the code-prefix search (`<code>-`) only as the fallback the spike proves necessary.

- [ ] **Step 1: Read** the merged #541 (`git log -3 -- backend/app/integrations/snipeit/plugin.py`), verify the consumed names above (structured candidates, the too-broad error and its 422 code) and correct the names here if they differ; if the structured candidates or the truncation code are missing, stop and ask for them in #541 rather than adding them in this task.
- [ ] **Step 2: Spike** (sub-location hierarchy, as above); record four lines in the PR description.
- [ ] **Step 3: Write the failing tests:**
  - `test_assets_listed_with_name_tag_model_status_location`, `test_paging_uses_offset_limit`, `test_sublocations_listed_as_loc_links`, `test_include_sublocations_adds_child_assets_with_child_code`, `test_child_bound_sets_truncated`, `test_asset_bound_sets_truncated`, `test_default_excludes_sublocations`, `test_location_resolved_once_for_label_and_assets` (request count of the code search is 1), `test_541_location_tests_pass_unchanged` (run `test_snipeit_plugin.py` location cases untouched).
  - Outcomes: `test_unknown_code_is_location_not_found_after_a_real_search`, `test_ambiguous_code_is_409_with_structured_candidates_capped_at_ten_and_total`, `test_candidate_names_come_from_structured_fields_not_exception_text` (the exception message contains a canary that must not appear), `test_truncated_search_is_422_app_lookup_too_broad_not_502`, `test_assets_route_uses_answered_and_adds_no_parallel_mapping`, `test_not_configured_is_503`, `test_upstream_5xx_and_timeout_are_502_integration_lookup_failed`, `test_error_bodies_do_not_echo_code`, `test_requires_read_scope`, `test_inbox_scope_refused`, `test_get_only`, `test_request_takes_a_gate_slot_and_one_deadline`.
  - Guard: the location rows and the candidate list are registered with `GUARDED_DTOS`; `test_canary_never_appears_with_switch_off` covers them (a canary in `assigned_to` of an asset row never appears in the asset list).
- [ ] **Step 4: Run.** FAIL. **Step 5: Implement** (`hardware?location_id=<id>`; children by the spike's result; the route maps the structured error fields and never exception text; never `Not found in Snipe-IT` for a value that was not sent).
- [ ] **Step 6: Run.** PASS. Counter-tests (one per row): remove the child bound (`test_child_bound_sets_truncated` fails by the request count); relay the exception message in the 409 body (`test_candidate_names_come_from_structured_fields_not_exception_text` fails alone); search the code twice or paste a second search loop (`test_location_resolved_once_for_label_and_assets` fails); map the too-broad error to 502 (`test_truncated_search_is_422_app_lookup_too_broad_not_502` fails); bypass `answered()` in the new route (`test_assets_route_uses_answered_and_adds_no_parallel_mapping` fails).
- [ ] **Step 7: Docs** `snipe-it.md` (en, de): scan a location label, list, sub-locations, the four outcomes, print from the list. **Step 8:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(snipeit): assets at a location (1.9.0 P4, #236)`.

---

### Task 11: E2E app fakes for search, details, images and the person switch; existing tests made data-driven

**Files:**
- Modify: `backend/tests/e2e_app.py` (`build_e2e_app()` clears the registry and registers `_FakeIntegration`, `_FakeGrocy`, `_FakeSpoolman`: they gain `search`, `details`, `image`, `canonical_id`, `location_assets` and a `show_person_names` setting), `frontend/e2e/fixtures.ts`, `frontend/e2e/integrations.spec.ts` (L52, L60 `toHaveCount(3)` lookup options, L72), `frontend/e2e/shell.spec.ts`, `frontend/e2e/nav-once.spec.ts` (sidebar lists), `frontend/src/shell/PhoneMenu.test.tsx` (L45 nav entries), `frontend/src/features/settings/integrations/IntegrationsOverview.test.tsx` (L54), `frontend/src/features/search/lookupSource.test.ts`, `frontend/src/features/search/registry.test.ts`
- Create: `backend/tests/helpers/fake_image_server.py` (a loopback HTTP server that serves invented JPEG/PNG/WebP/SVG bodies and a 304 on a matching ETag, so the real fetch path of Tasks 2 and 3 runs in e2e: the base address is loopback, which the proxy allows), `backend/tests/helpers/__init__.py` check
- Test: `backend/tests/unit/test_e2e_app_fakes.py`

**Interfaces:**
- Consumes: Tasks 1-10. Produces: e2e fakes with the same method names as the real plugins: `search(query, *, offset, limit) -> SearchHits` (invented Dell assets, a location, a spool, a product), `details(identifier) -> ItemDetails` (the asset carries `assigned_to` with `person=True`, canary-free invented name `Alex Example`), `image(identifier) -> UpstreamImage` (pointing at the fake image server) or `Generated`, `location_assets(...)`; `POST /__e2e/person-names` (control route next to the existing `_control` routes) switches `show_person_names`; existing e2e and unit assertions that hard-code three integrations or fixed sidebar lists read the capability data from `/api/v1/info` instead (so adding Kept in Task 18 and Paperless in Task 22 breaks nothing).
- The Kept fake joins in Task 20 and the Paperless HTTP fakes (two hosts) in Task 30; both extend this file.

- [ ] **Step 1: Write the failing tests:** `test_e2e_fakes_satisfy_the_plugin_protocols` (isinstance of `SearchablePlugin`, `DetailsPlugin`, `ImagePlugin`, `RecognisingPlugin`), `test_fake_search_returns_invented_hits_only`, `test_fake_image_server_serves_a_valid_jpeg_and_a_304`, `test_person_names_control_route_switches_the_setting`; in the frontend, the changed existing specs first fail against a hard-coded count: change them to derive the expected list from `/api/v1/info` and run them red against a temporarily extended fake list, then green.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the fakes and the control route. **Step 4: Run** `pytest backend/tests/unit/test_e2e_app_fakes.py -v` and the changed Vitest files; run the changed Playwright specs once (`pnpm playwright test e2e/integrations.spec.ts e2e/shell.spec.ts e2e/nav-once.spec.ts`). PASS. Counter-test: drop `image` from one fake; `test_e2e_fakes_satisfy_the_plugin_protocols` fails.
- [ ] **Step 5: Commit** `test(e2e): fakes for search, details, images and the person switch (1.9.0 P4)`.

---

---

### Task 12: Frontend foundation: capabilities from `/info`, search client and hooks

**Files:**
- Modify: `frontend/src/features/lookup/apps.ts` (`LOOKUP_APPS` removed; `useLookupApps()` for components and the plain accessor `lookupAppsNow(queryClient): readonly LookupApp[]` / `isLookupAppNow(queryClient, value)` for non-component helpers, both reading the cached `/info`; `QR_PATH_APP` stays), every other consumer of `LOOKUP_APPS` / `isLookupApp`: `frontend/src/features/inbox/InboxPage.tsx`, `InboxLine.tsx`, `InboxSheetSection.tsx`, `frontend/src/features/sheets/SheetDetail.tsx`, `CellPanel.tsx`, `cellRecord.tsx`, `frontend/src/features/integrations/api.ts`, `IntegrationPage.tsx`, `frontend/src/features/search/lookupSource.ts` (apps without the `lookup` capability, Paperless, are never offered as item pages: `useConfiguredIntegrations`, the sidebar and `PhoneMenu` filter by capability), `frontend/src/features/settings/integrations/apps.ts`, `frontend/src/features/lookup/cart.ts`, `frontend/src/features/lookup/api.ts`
- Create: `frontend/src/features/search/api.ts`, `frontend/src/features/lookup/details.ts`, `frontend/src/features/lookup/ItemImage.tsx`
- Test: `frontend/src/features/lookup/apps.test.ts`, `frontend/src/features/search/api.test.tsx`, `frontend/src/features/lookup/ItemImage.test.tsx`

**Interfaces:**
- Produces: `useLookupApps(): readonly LookupApp[]` (from `/info` capabilities with `lookup`); `useIntegrationSearch(app, q)` (TanStack Query, debounce 300 ms, min 2 chars) returning `LookupPage`; `useSearchAll(q)` returning `AggregateSearch`; `useItemDetails(app, id)`; `ItemImage({app, id, size, alt})` component (loads `/image?size=`, quiet placeholder on 404 or error, fixed box so layout does not shift).

- [ ] **Step 1: Write the failing tests:** `useLookupApps returns the apps with the lookup capability`, `useLookupApps does not contain paperless`, `lookupAppsNow reads the cached info outside React`, `the sidebar lists no item page for an app without the lookup capability`, `useIntegrationSearch waits 300 ms and ignores one character`, `useIntegrationSearch drops a stale answer when the query changed`, `useSearchAll maps a failed group to its status`, `ItemImage shows the placeholder on 404`, `ItemImage shows the placeholder on a network error`, `ItemImage keeps its box size while loading`.
- [ ] **Step 2: Run** `pnpm vitest run <files>`. FAIL. **Step 3: Implement.** Replace each `LOOKUP_APPS` use (`isLookupApp`, `IntegrationPage`, search sources) by the hook or a guard that reads the same data.
- [ ] **Step 4: Run** the files plus the existing `apps.test.ts` cases. PASS. **Step 5:** `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): capability-driven app lists and search client (1.9.0 P4)`.

---

### Task 13: Search in one integration (P4-1)

**Files:**
- Create: `frontend/src/features/integrations/IntegrationSearch.tsx`, `frontend/src/features/integrations/SearchHitRow.tsx`
- Modify: `frontend/src/features/integrations/IntegrationPage.tsx` (`Finder`), `frontend/src/features/integrations/ItemList.tsx`, `frontend/src/i18n/locales/{en,de}/messages.po`, `website/src/content/docs/using/search.md` (en, de)
- Test: `frontend/src/features/integrations/IntegrationSearch.test.tsx`, `frontend/e2e/search-one.spec.ts`

**Interfaces:**
- Consumes: Task 12 hooks. Produces: `<IntegrationSearch app />` (label "Search or enter an ID"; ID-looking input still opens directly via `resolveInput`; hits as you type; first hit active; arrows and Enter; 44 px targets; add-to-inbox button per row using the P3 inbox add API with lookup source = the app and the hit id; skeleton, no-results panel, calm error).

- [ ] **Step 1: Load the design skills** (`taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`) and open `docs/designs/1.9.0/p4-01-search-one.html` states `results`, `loading`, `none`, `error`, `start`, `german`.
- [ ] **Step 2: Write the failing tests:** `an ID-looking input opens the item directly`, `typing Dell shows hits with kind, decision line and thumbnail`, `Enter opens the first hit`, `arrow keys move the active hit`, `no results shows the neutral panel`, `an upstream error shows a calm message and Search again`, `add to inbox posts the hit id and keeps focus`, `a hit without image shows the placeholder`, `the field and first hits stay visible on a 390x420 viewport` (e2e, short-viewport emulation of the on-screen keyboard).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** to the mockup. **Step 5: Run** unit and `pnpm playwright test e2e/search-one.spec.ts` (Task 11 fakes: Snipe-IT search and the fake image server). PASS; take light/dark screenshots at 1280 and 390 px, plus the keyboard-open shot, into the PR.
- [ ] **Step 6: i18n** extract, fill `de`, compile strict. **Step 7: Docs** `using/search.md` (en, de) for the field. **Step 8:** commit `feat(frontend): search in one integration (1.9.0 P4, #242)`.

---

### Task 14: Search across all integrations (P4-2)

**Files:**
- Modify: `frontend/src/features/search/GlobalSearch.tsx`, `SearchDialog.tsx`, `SearchResults.tsx`, `registry.ts`, `useSearch.ts`
- Create: `frontend/src/features/search/AllResults.tsx`
- Test: `frontend/src/features/search/AllResults.test.tsx`, `frontend/e2e/search-all.spec.ts`

**Interfaces:**
- Consumes: Task 12 `useSearchAll`, Task 7 route. Produces: grouped result with counts, exact match(es) first, "Show all N" (links to the integration page with `q`), a failed group as a calm notice with "Search again", full-height sheet on phones.

- [ ] **Step 1: Load design skills;** open `p4-02-search-all.html` states `results`, `exact`, `partial`, `loading`, `none`, `down`.
- [ ] **Step 2: Write the failing tests:** `groups show their honest counts`, `an exact match is listed first and not repeated in its group`, `two exact matches are both shown`, `a timed-out group shows the notice and the others stay`, `all groups failed says so`, `Show all N opens the per-integration list with the query`, `Search again re-runs only the failed group`, `phone sheet fills the height and keeps the field visible with the keyboard open` (e2e).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e (Task 11 fakes). PASS; screenshots as in Task 13.
- [ ] **Step 6:** i18n; docs `using/search.md` additions; commit `feat(frontend): search across integrations (1.9.0 P4, #343)`.

---

### Task 15: Item page with details and picture (P4-3)

**Files:**
- Modify: `frontend/src/features/lookup/ItemView.tsx`, `frontend/src/features/lookup/ItemPreview.tsx`
- Create: `frontend/src/features/lookup/DetailsPanel.tsx`
- Test: `frontend/src/features/lookup/DetailsPanel.test.tsx`, `frontend/src/features/lookup/ItemView.test.tsx` (extend), `frontend/e2e/item-details.spec.ts`

**Interfaces:**
- Consumes: `useItemDetails`, `ItemImage`. Produces: title and picture, then Preview, Print, then "Details from <app>"; masked row for a `restricted` fact with one sentence; money and dates formatted from typed values in the viewer's locale (`Intl`); omitted fields; image error shows the placeholder; on a phone the print controls are never pushed below the details.

- [ ] **Step 1: Load design skills;** open `p4-03-item-details.html` states `hidden`, `shown`, `noimage`, `imgerror`.
- [ ] **Step 2: Write the failing tests:** `a restricted fact renders as masked row with the hint`, `a shown person row displays the name`, `money is formatted in the locale from value and currency`, `a date is formatted from ISO in the locale`, `missing fields are not rendered`, `print controls come before details on 390px`, `image error shows the placeholder`, `details failure does not block printing`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e (Task 11 fakes; Snipe-IT item: model, serial, location visible; the person row masked until `POST /__e2e/person-names` switches it on). PASS; screenshots.
- [ ] **Step 6:** i18n; docs (`using/` item page, en, de); commit `feat(frontend): item page with details and picture (1.9.0 P4, #244, #28)`.

---

### Task 16: "Item details" panel with the person switch (P4-4)

**Files:**
- Create: `frontend/src/features/settings/integrations/ItemDetailsPanel.tsx`
- Modify: `frontend/src/features/settings/integrations/ConnectionTab.tsx`, `frontend/src/features/settings/api.ts`
- Test: `frontend/src/features/settings/integrations/ItemDetailsPanel.test.tsx`, `frontend/e2e/integration-settings.spec.ts` (extend)

**Interfaces:**
- Produces: panel below the connection, shown only when the integration's `/info` entry lists a person fact key (`person_facts: string[]` added to the `/info` integration entry in this task, backend one-line change in `routes/info.py` plus test `test_info_lists_person_fact_keys`); switch saved with the page's Save button and part of the unsaved-changes guard; off by default.

- [ ] **Step 1: Load design skills;** open `p4-04-person-names-switch.html` states `off`, `on`.
- [ ] **Step 2: Write the failing tests:** `the panel appears for snipeit and not for grocy, spoolman, kept`, `the switch is off by default`, `saving writes integrations.snipeit.show_person_names`, `leaving with an unsaved switch change asks first`, `a non-admin sees no panel`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** (and the `/info` field). **Step 5: Run.** PASS; screenshots. **Step 6:** i18n; docs (`snipe-it.md` en, de if text changed); regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(settings): item details panel with the person switch (1.9.0 P4, #244)`.

---

### Task 17: Snipe-IT location page (P4-5)

**Files:**
- Create: `frontend/src/features/lookup/LocationPage.tsx`, `frontend/src/features/lookup/useLocationAssets.ts`
- Modify: `frontend/src/app/router.tsx` (scan path `loc:`), `frontend/src/features/scan/ScanScreen.tsx`
- Test: `frontend/src/features/lookup/LocationPage.test.tsx`, `frontend/e2e/location.spec.ts`

**Interfaces:**
- Consumes: Task 10 route and its problem bodies (409 `app-lookup-ambiguous` with `error_detail` candidates and total, 422 `app-lookup-too-broad`). Produces: the five drawn states (`default`, `sublocations`, `several`, `notfound`, `down`) plus the truncated-search notice of #541, each with its own message; tri-state select with the count ("3 of 6 selected"); add to inbox (P3 inbox API, source `snipeit`, asset ids) or print now with the usual printer and layout; "Print a label for this location"; paging over 50 rows with a visible note; "select all N" only up to the #383 bulk threshold; truncation note when `truncated`.

- [ ] **Step 1: Load design skills;** open `p4-05-snipeit-location.html` all five states.
- [ ] **Step 2: Write the failing tests:** `notfound shows the code as text and never says Not found in Snipe-IT for an unsent value`, `several lists the structured candidates (id and name, at most 10) and the total and asks which one`, `a 422 app-lookup-too-broad shows the calm "use a longer code" notice (not the down state)`, `down says Snipe-IT could not be reached`, `select all selects the shown page and states the count`, `add to inbox sends the selected asset ids`, `print location label prints the location's own label`, `sublocations toggle re-queries with include_sublocations`, `truncation note is shown when the response is truncated`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on the Task 11 fakes. PASS; screenshots. **Step 6:** i18n; commit `feat(frontend): Snipe-IT location page (1.9.0 P4, #236)`.

---

### Task 18: Kept connection settings, plugin lookup, search, details and image

**Files:**
- Create: `backend/app/integrations/kept/__init__.py`, `backend/app/integrations/kept/plugin.py`, `backend/app/integrations/kept/codes.py`, `docs/decisions/0081-kept-is-a-read-only-integration.md`
- Modify: `backend/app/config.py` (`kept_url: str = ""`, `kept_web_url: str = ""`, `kept_token: SecretStr`, `kept_timeout: float = 5.0`; the `_integration()` helper binds each setting to a `Settings` field), `backend/.env.example` and `examples/.env.example` (`test_config_env_fields.py`, `test_env_example_matches_settings.py`), `backend/tests/integration/api/test_person_names_guard.py` (Kept DTOs appended to `GUARDED_DTOS`), `backend/pyproject.toml` (entry point `kept = "app.integrations.kept.plugin:KeptPlugin"`; in a development environment `pip install -e backend` again, entry points are read at install time), `backend/app/settings_store/registry.py` (`kept` with `web=True`, secret `token`), `backend/app/settings_store/probes.py`, `backend/app/integrations/capabilities.py` (`kept`: lookup, search, details; `INTEGRATIONS` in registry/info follow), `backend/app/api/routes/qr.py` (`/l/<code>` landing), `backend/app/inbox/sources.py` (lookup source only, no rule source), `docs/decisions/README.md`, `register.md` (D72), `website/src/content/docs/integrations/kept.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_kept_plugin.py`, `backend/tests/unit/integrations/test_kept_codes.py`, `backend/tests/unit/test_kept_settings.py`

**Interfaces:**
- Produces: `fold_short_code(value: str) -> str | None` (accepts `7KQ-4MZ`, `7kq4mz`, `/l/<code>` link, `/t/<id>` link; returns the 6 characters upper-case without hyphen, or `None`); `KeptPlugin(StoreBoundPlugin)` with `name="kept"`, `lookup`, `search`, `details`, `image`, `recognises`; kinds `place`, `container` (`isContainer: true`), `thing`; settings `integrations.kept.url`, `.web_url`, `.token` (scope `read`, sealed, URL-bound like Spoolman, ADR 0073), `.timeout`; probe via a read call (outcomes `connected`, `not_configured`, `access_denied`, `not_reachable`, `error`). No person facts, so no switch.

- [ ] **Step 1: Spike** (read-only against the maintainer's Kept; nothing real committed): confirm the REST routes for search, thing, place, container contents and the picture, and the short-code form. Record invented fixtures; four-line note in the PR. Spec gap: the exact Kept API is not named in the spec.
- [ ] **Step 2: Write the failing tests:** codes: `test_fold_accepts_hyphen_case_and_links`, `test_fold_rejects_wrong_length_and_bad_characters`; plugin: `test_classifies_container_place_thing`, `test_lookup_by_short_code_link_and_thing_id`, `test_search_facts_kind_name_brand_model_place_path`, `test_details_have_no_person_fields`, `test_container_details_include_contents_count`, `test_image_path_under_base`, `test_error_paths_401_404_429_500_timeout`, `test_kept_receives_only_get_requests` (fake Kept fails on any non-GET), `test_token_never_in_errors_logs_or_responses`, `test_changing_address_requires_token_again`, `test_labelprinted_flag_untouched`; settings: `test_kept_keys_registered_with_sealed_token`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** following the Spoolman plugin and settings pattern; register the entry point; update `INTEGRATION_APPS` consumers via `CAPABILITIES` (`test_hardcoded_app_lists_agree_with_capabilities` from Task 1 must pass with `kept`).
- [ ] **Step 5: Run** the files and Task 1's guard. PASS. Counter-test: let `lookup` send a PATCH; `test_kept_receives_only_get_requests` fails.
- [ ] **Step 6: ADR 0081**: one decision, Kept is a read-only integration (builds on milestone decision D2, #173; `Related: 0049, 0073`): sealed token scope `read`, nothing written back, three label kinds, no person fields in 1.9.0. Register D72.
- [ ] **Step 7: Docs.** Rewrite `kept.md` (en, de): Kept is now an integration (connection, search, labels); keep the API-key route for Kept printing through the hub documented as the push path. **Step 8:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); add `kept` to `CAPABILITIES`, `InfoIntegration.name`, `AppLiteral` and the schema literals (Task 1's guard must stay green); commit `feat(kept): read-only Kept integration (1.9.0 P4, #173)`.

---

### Task 19: Kept labels: line rules, container/place/thing mapping, two copies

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

### Task 20: Kept settings tab and label defaults in the UI (P4-6)

**Files:**
- Modify: `backend/tests/e2e_app.py` (a registered `kept` fake with search, details, image and a container, a place and a thing; extends Task 11), `frontend/src/features/lookup/labelUrl.ts` and `labelUrl.test.ts` (`/l/<code>` and `/t/<id>` links), `frontend/src/features/lookup/apps.ts` (`QR_PATH_APP` gains `l` and `t`), `frontend/src/features/integrations/useKnownBase.ts` (`SAMPLE_PATH: Record<LookupApp, ...>` gains `kept`), `frontend/src/features/scan/ScanScreen.tsx` (parse the Kept link forms), `frontend/src/app/router.tsx` (route `/l/$code`; the placeholder `/kept` route and its `NAV_GROUPS` entry with `FEATURES["kept"]` are reused as the integration page or removed, one choice stated in the commit), `frontend/src/shell/PhoneMenu.test.tsx`, `frontend/src/features/settings/integrations/apps.ts`, `tabs.ts`, `ConnectionTab.tsx`, `frontend/src/features/lookup/apps.ts` (`APP_NAMES`, content types for `kept`), print dialog defaults (`frontend/src/features/lookup/ItemView.tsx`), `frontend/src/features/lookup/cart.ts`
- Test: `frontend/src/features/settings/integrations/kept.test.tsx`, `frontend/src/features/lookup/keptDefaults.test.tsx`, `frontend/e2e/kept.spec.ts`

**Interfaces:**
- Produces: `kept` in `INTEGRATION_APPS` with `INTEGRATION_NAMES.kept = "Kept"`, `SECRET_SUFFIX.kept = "token"`, tabs `[connection]`; the print dialog preselects 62 mm, compact, across, `qr_three_lines` and copies 2 for a container, editable; a preview with the line sources (mockup P4-6).

- [ ] **Step 1: Load design skills;** open `p4-06-kept-label.html` states `container`, `place`, `thing`.
- [ ] **Step 2: Write the failing tests:** `kept appears in the integration overview with its connection tab`, `the token field is sealed and re-entry is demanded after an address change`, `a container item preselects two copies and the compact preset`, `a place item preselects one copy`, `the preview shows the three line sources`, `the copies field is editable on a phone with the keyboard open` (e2e on the Kept fake), `a scanned /l/<code> link opens the Kept item`, `a /t/<id> link opens the thing`, `kept appears in the sidebar and phone menu exactly once`; the shared `/info`-driven assertion helper of Task 11 is extended so the sidebar and overview tests pick up `kept` without being edited again.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on a fake Kept. PASS; screenshots. **Step 6:** i18n; commit `feat(frontend): Kept settings and label defaults (1.9.0 P4, #173)`.

---

### Task 21: Paperless spike (read-only, before any ASN task)

**Files:**
- Create: `backend/tests/fixtures/integrations/paperless/` (invented JSON fixtures only), `docs/superpowers/plans/notes/` is **not** used; the findings go into the PR description and the fixtures
- Test: none (the fixtures are consumed by Task 22 and Task 28)

**Interfaces:**
- Produces: written answers to five questions, each stated as a fact plus the invented fixture that shows it: (1) the exact ASN barcode parsing and zero-padding with the instance's prefix; (2) that `GET /api/documents/?archive_serial_number__isnull=false&fields=archive_serial_number&ordering=archive_serial_number&page_size=100` pages without `content` and the largest page the server accepts; (3) whether any API exposes the barcode prefix (else the badge falls back as spec 10.1); (4) `GET /api/documents/next_asn/` with deleted documents (and a trashed document holding an ASN); (5) that the ASN barcode text with a letters-only marker and hyphens (`<prefix><marker>-<number>`) reduces to the integer (read the consumer source and the setting's documentation; the operator already verified `src/documents/barcodes.py`: one prefix per instance, prefix stripped, every non-digit removed, integer parsed).

- [ ] **Step 1: Run** the calls read-only (GET) against the maintainer's Paperless with a read-only token from the secret store; no write call, no content field requested, no output saved verbatim and **no output file outside the scratchpad**; nothing real is committed.
- [ ] **Step 2: Write the invented fixtures** (`documents_page_1.json`, `documents_last_page.json`, `next_asn.json`, a 401 and a 500 body) shaped like the real answers with made-up ASNs.
- [ ] **Step 3: Check** `grep -rniE 'example|[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}' backend/tests/fixtures/integrations/paperless` shows only invented values; no hostname, token or document title.
- [ ] **Step 4: Record** the five answers in the PR description and, if the prefix cannot be read, mark the badge fallback "cannot be checked" as binding for Task 29 and Task 30.
- [ ] **Step 5: Commit** `test(paperless): invented fixtures from the ASN spike (1.9.0 P4, #151)`.

---

### Task 22: Paperless read client (per connection) and the default connection's ASN settings

**Files:**
- Create: `backend/app/integrations/paperless/__init__.py`, `backend/app/integrations/paperless/client.py`
- Modify: `backend/app/settings_store/registry.py` (`integrations.paperless.asn_prefix` default `ASN`, `asn_stale_days` int default 30; these describe the connection `default`; `asn_padding` stays as the default series' padding, int default 5), `backend/app/settings_store/probes.py`, `backend/app/main.py` (client lifecycle), `website/src/content/docs/integrations/paperless.md` and `de/…`
- Test: `backend/tests/unit/integrations/test_paperless_client.py`, `backend/tests/unit/test_paperless_settings.py`

**Interfaces:**
- Consumes: Task 21 fixtures. Produces: `class PaperlessClient(base_url: str, token: str, timeout: float)` (one instance per connection; built by `PaperlessConnections.client(connection_id)` in Task 24) with `async def assigned_asns(self, *, cap: int = 100_000) -> frozenset[int]` (request asserts: filter `archive_serial_number__isnull=false`, `fields=archive_serial_number`, ordering by ASN, page size per Task 21, no `content`); `async def highest_asn(self, *, within: tuple[int, int] | None = None) -> int | None` (one descending row, with `ASN__lte`/`__gte` range filters when `within` is given); `async def next_asn(self) -> int`; `async def barcode_prefix(self) -> str | None` (or `None` when not readable); `class TooManyDocumentsError(Exception)`; `class PaperlessUnavailableError(Exception)`. A 30 s in-process cache of the assigned set per request burst.

- [ ] **Step 1: Write the failing tests:** `test_assigned_asns_pages_until_exhausted`, `test_request_has_fields_filter_ordering_and_no_content`, `test_cap_exceeded_raises_too_many_documents_not_partial_set`, `test_highest_reads_one_row_descending`, `test_highest_within_range_adds_range_filters`, `test_next_asn_cross_check`, `test_unauthorised_forbidden_and_5xx_map_to_unavailable`, `test_timeout_and_connect_error_map_to_unavailable`, `test_token_never_in_errors_or_logs`, `test_client_issues_only_get_requests`, `test_cache_expires_after_thirty_seconds`; settings: `test_asn_settings_defaults`, `test_padding_bounds_3_to_10`, `test_marker_digits_not_allowed_in_the_label_text_part` (Paperless strips the prefix first and then drops every non-digit, so only the marker and number part must be digit-safe; the prefix itself may contain digits, that is not tested as an error).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** (read-only token documented as sufficient; every request goes through a gate slot and the per-request deadline, ADR 0069; `Accept-Encoding: identity`). **Step 4: Run.** PASS. Counter-tests: drop `fields=` (`test_request_has_fields_filter_ordering_and_no_content` fails); drop the cap (`test_cap_exceeded_raises_too_many_documents_not_partial_set` fails); drop the range filters (`test_highest_within_range_adds_range_filters` fails).
- [ ] **Step 5: Docs** `paperless.md` (en, de): connection, read-only token, what the hub reads (ASN only), prefix setting. **Step 6:** commit `feat(paperless): read client and ASN settings (1.9.0 P4, #151)`.

---

### Task 23: Reservations, series and connection tables, number sets, migration and ADR 0082

**Files:**
- Create: `backend/app/models/asn.py` (`AsnReservation`, `AsnSeries`, `PaperlessConnection`), `backend/app/asn/__init__.py`, `backend/app/asn/numbers.py`, `backend/app/asn/ranges.py`, `backend/app/asn/text.py`, `backend/tests/unit/asn/__init__.py`, `backend/alembic/versions/2026_12_16_0001-20261216p1_asn_series_reservations.py`, `docs/decisions/0082-asn-numbers-come-from-four-sets.md`
- Modify: `backend/app/models/sheet.py` (`Sheet.asn: bool`, default false, server default false), `backend/app/models/__init__.py`, `docs/decisions/README.md`, `docs/decisions/register.md` (D73)
- Test: `backend/tests/unit/asn/test_numbers.py`, `backend/tests/unit/asn/test_ranges.py`, `backend/tests/unit/asn/test_text.py`, `backend/tests/integration/test_asn_migration.py`

**Interfaces:**
- Produces: `PaperlessConnection(id uuid pk, slug str unique, name str, url str, token sealed, timeout float, prefix str)` for **additional** connections (the connection `default` is read from the existing `integrations.paperless.*` settings, no data moves; Task 24 reserves the slug and defines the in-use checks, no foreign key points at the non-row `default`); `AsnSeries(id, connection_id (slug), name, marker str, range_from int, range_to int, padding int)` with `CHECK range_from <= range_to` and `CHECK padding BETWEEN 3 AND 10`; `AsnReservation` table `asn_reservations(connection_id, number int, series_id, state str, sheet_id uuid null (plain column, no foreign key), sheet_code str null, cell_no int null, job_id uuid null, created_at, state_changed_at, released_confirmed bool)` (`cell_no` as on `sheet_cells`; `sheet_code` is stored so the stale list still names the sheet after the sheet row is purged), **primary key (connection_id, number)**, `CHECK state IN ('pending','printed','seen','lost','released')`; one row per (connection, number) (a `released` row is reused: re-reserving updates it to `pending`); `sheets.asn` column (the logic that uses it is Task 25).
- Number logic is split by mode so each mode reads only what it needs (spec 10.5): `def pick_fill_gaps(assigned: frozenset[int], held: frozenset[int], rng: tuple[int, int], count: int) -> list[int]` (assigned from Paperless, `held` = hub reservations in `pending`/`printed`/`lost`; only inside the range); `def pick_continue(highest_assigned: int | None, held: frozenset[int], rng: tuple[int, int], count: int) -> list[int]` (starts after the highest number inside the range across the Paperless highest and the held set, or at `range_from`); both raise `SeriesExhaustedError` before anything is reserved; `async def held_numbers(session, connection_id: str, rng) -> frozenset[int]`; `def asn_text(prefix: str, marker: str, number: int, padding: int) -> str` (`ASN00107`, or `ASN-GEM-20107` with a marker; always starts with the instance prefix).
- `def compress(numbers: Sequence[int], *, prefix: str, marker: str, padding: int, open_from: int | None = None) -> str` (`ASN00107, 00112, 00118–00121`, and with `open_from` the open tail `, then from 00461`).

- [ ] **Step 1: Write the failing tests:**
  - Numbers (spec 14): `test_fill_gaps_prints_7_12_then_141` (Paperless 1–100 except 7 and 12, 101–140 `printed`), `test_continue_starts_at_141`, `test_continue_uses_highest_within_range_only`, `test_continue_needs_only_the_highest_assigned_number` (the function takes no full set), `test_free_numbers_only_inside_series_range`, `test_used_up_range_raises_series_exhausted_before_any_reserve`, `test_assigned_number_outside_every_series_still_blocks_its_integer`, `test_lost_number_never_free_and_counts_for_highest`, `test_released_number_is_free_again`, `test_seen_reservation_counts_as_assigned`, `test_uniqueness_is_per_connection_by_integer` (the same integer in two connections reserves independently, twice in one connection is refused; the test inserts the same integer under two prefixes in one connection), `test_prefix_and_marker_change_keep_reservations`.
  - Ranges: `test_compress_examples` (`ASN00107, 00112, 00118–00121`), `test_compress_with_open_tail_says_then_from_00461`, `test_compress_single_and_empty`.
  - Text: `test_text_starts_with_instance_prefix`, `test_text_with_marker_is_prefix_marker_hyphen_padded_number`, `test_text_without_marker_is_prefix_padded_number`.
  - Migration: `test_upgrade_creates_three_tables_and_sheet_column_downgrade_removes`, `test_existing_sheets_get_asn_false`, `test_single_new_revision_on_top_of_the_current_head`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the models, the migration (`down_revision` = head at execution time, `alembic heads`), `pick_fill_gaps`, `pick_continue`, `compress`, `asn_text`.
- [ ] **Step 4: Run** `pytest backend/tests/unit/asn backend/tests/integration/test_asn_migration.py -v`. PASS. Counter-tests, each failing for its own row: key reservations by (prefix, number) (`test_uniqueness_is_per_connection_by_integer` fails); let `pick_continue` take the full assigned set (`test_continue_needs_only_the_highest_assigned_number` fails); ignore the range in `pick_fill_gaps` (`test_free_numbers_only_inside_series_range` fails); drop `open_from` handling (`test_compress_with_open_tail_says_then_from_00461` fails).
- [ ] **Step 5: ADR 0082** (owner side): one decision, the four number sets (assigned read live, printed-not-scanned, lost, free), uniqueness by (connection, integer), outcome rules for unconfirmed jobs; settles milestone decision D19 (#151); `Related: 0053, 0054`. Register D73. The connection and series decision (ADR 0083) and the ASN-tagged sheets (ADR 0084) are separate records, one per task.
- [ ] **Step 6: Commit** `feat(asn): reservations, series tables and number sets (1.9.0 P4, #151)`.

---

---

### Task 24: Paperless connections and ASN series: service, validation and API

**Files:**
- Create: `backend/app/asn/connections.py`, `backend/app/asn/series.py`, `backend/app/api/routes/asn_admin.py`, `backend/app/schemas/asn.py`, `docs/decisions/0083-paperless-connections-and-asn-series.md`
- Modify: `backend/app/main.py` (router, per-connection client cache), `backend/app/settings_store/probes.py` (probe by connection), `backend/app/api/error_handlers.py`, `backend/app/integrations/paperless/client.py`, `website/src/content/docs/integrations/paperless.md` and `de/…`, `docs/decisions/README.md`, `docs/decisions/register.md` (D74)
- Test: `backend/tests/unit/asn/test_series_validation.py`, `backend/tests/integration/api/test_asn_connections.py`, `backend/tests/integration/api/test_asn_series.py`

**Interfaces:**
- Consumes: Task 22 `PaperlessClient`, Task 23 models. Produces: `class PaperlessConnections` with `list() -> list[ConnectionView]` (the `default` connection first, then table rows; no token in any view), `client(connection_id: str) -> PaperlessClient`, `create/update/delete`, `probe(connection_id) -> ProbeOutcome` (the probe outcomes of P2: `connected`, `not_configured`, `access_denied`, `not_reachable`, `error`); `def validate_series(connection_id: str, candidate: SeriesIn, existing: Sequence[AsnSeries]) -> None` raising `SeriesInvalidError(code)`.
- Routes: `GET /api/v1/asn/connections` (print scope: id, name, prefix, probe state, series count); connection create/update/delete and `POST .../{connection}/probe` (admin scope); series list (print scope) and create/update/delete under `/api/v1/asn/connections/{connection}/series` (admin scope). Error codes (fixed texts): `asn_series_overlap` 422, `asn_marker_has_digits` 422, `asn_series_range_invalid` 422, `paperless_connection_in_use` 422 (a connection with series or reservations, or the `default` connection; checked explicitly, no foreign key points at the non-row `default`), `paperless_connection_not_found` 404, `asn_series_in_use` 422 (deleting a series that has reservations), `asn_series_range_excludes_reservations` 422 (an edit whose new range leaves a reservation of the series outside it), `paperless_connection_slug_reserved` 422 (`default` is a reserved slug). Token sealed and URL-bound like the others (ADR 0049/0073): changing the address requires the token again.
- Rules: the slug `default` is reserved for the settings-backed connection and every slug is **immutable** after creation; `ConnectionView.prefix` for `default` is the setting `integrations.paperless.asn_prefix`; editing or deleting a connection invalidates its cached client and the 30 s assigned-set cache; a marker edit keeps all reservations (the marker is presentation only).
- Behaviour: every connection has the implicit series `default` (no marker, range 1 to 99,999,999, padding from `asn_padding`), listed with `implicit: true`, not deletable while it is the only series.

- [ ] **Step 1: Write the failing tests:**
  - Validation: `test_marker_with_digit_refused` (`G3M` → `asn_marker_has_digits`), `test_marker_letters_only_up_to_eight`, `test_overlap_on_same_connection_refused` (also on edit, also touching ranges `1-100` and `100-200`), `test_same_range_on_different_connections_accepted`, `test_range_from_must_not_exceed_to`, `test_padding_bounds`, `test_editing_a_series_does_not_overlap_itself`.
  - Connections: `test_default_connection_listed_first_without_token`, `test_create_connection_seals_token_and_never_returns_it`, `test_token_never_in_response_logs_or_errors`, `test_changing_url_requires_token_again`, `test_probe_outcomes_connected_access_denied_not_reachable_error`, `test_probe_timeout_and_connect_error_map_to_not_reachable`, `test_connection_with_series_or_reservations_cannot_be_removed`, `test_default_connection_cannot_be_removed`, `test_slug_default_is_reserved_and_slugs_are_immutable`, `test_default_connection_prefix_comes_from_the_asn_prefix_setting`, `test_implicit_series_listed_with_implicit_true_and_not_deletable_while_only_series`, `test_series_with_reservations_cannot_be_deleted`, `test_range_edit_excluding_a_reservation_is_refused`, `test_marker_edit_keeps_reservations`, `test_editing_a_connection_invalidates_its_client_cache`, `test_series_and_connection_writes_are_admin_only_and_audited`, `test_write_db_error_leaves_state_unchanged`.
  - `test_each_connection_gets_its_own_client_with_its_own_token` (two fake Paperless hosts, each sees only its own token).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** `validate_series` as a pure function (range intersection per connection; marker regex `[A-Za-z]{0,8}`), the connection service on the secret box, and the routes. **Step 4: Run.** PASS. Counter-tests, one per row: compare ranges across all connections (`test_same_range_on_different_connections_accepted` fails alone); drop the digit check (`test_marker_with_digit_refused` fails alone); allow slug edits (`test_slug_default_is_reserved_and_slugs_are_immutable` fails); skip the reservation check on range edit (`test_range_edit_excluding_a_reservation_is_refused` fails); keep the cached client after an edit (`test_editing_a_connection_invalidates_its_client_cache` fails); drop the admin dependency (the admin-only test and the route guard fail).
- [ ] **Step 5: Docs** `paperless.md` (en, de): several connections, one prefix per instance, series, marker and range rules, the label text, a worked example (`ASN-GEM-20107`). **Step 6: ADR 0083** (owner side): one decision, Paperless connections and ASN series (operator decision 2026-12-15): several named connections with their own prefix and integer space, several series per connection (letters-only marker, non-overlapping range, padding), label text `<instance prefix><marker>-<number>`, numbers only inside the range; refines the uniqueness rule of ADR 0082 to per connection; `Related: 0082, 0049, 0073`. Register D74. **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(asn): Paperless connections and series (1.9.0 P4, #151)`.

---

### Task 25: ASN-tagged sheets: listing, exclusion from other fillers, refusal of manual prints, ADR 0084

**Files:**
- Modify: `backend/app/sheets/sheet_service.py` (`create_sheet_locked(..., asn: bool = False)`), `backend/app/sheets/grocy_sheet.py` (`choose_grocy_sheet`), `backend/app/inbox/sheet_plan.py`, `backend/app/schemas/sheets.py` (`asn: bool` on the sheet detail and list rows), `backend/app/repositories/sheets.py` (an `asn` filter on the list and on the free-sheet queries), `backend/app/api/routes/sheet_print.py`, `backend/app/api/routes/inbox_sheet.py`, `backend/app/sheets/print_service.py` (every explicit target entry point), `backend/app/api/error_handlers.py` and the known-print-errors registry (`sheet_reserved_for_asn`, 409), `backend/app/api/routes/asn.py` (create) with `GET /api/v1/asn/sheets?type=` , `backend/app/main.py` (router registration; every route uses `require_print`, the route-auth guardrail checks it), `frontend/src/features/sheets/print/SheetPicker.tsx`, `SheetChoice.tsx` and `plan.ts` (`fittingFirst` and the choice skip ASN sheets), `frontend/src/api/schema.gen.ts`, `website/openapi/labelyard.json`, `docs/decisions/0084-asn-sheets-take-only-asn-labels.md`, `docs/decisions/README.md`, `docs/decisions/register.md` (D75), `website/src/content/docs/using/asn-labels.md` (create) and `de/…`
- Test: `backend/tests/unit/sheets/test_asn_sheets_excluded.py`, `backend/tests/integration/api/test_asn_sheets.py`, `backend/tests/integration/api/test_known_print_errors_guardrail.py` (existing guard stays green), `frontend/src/features/sheets/print/plan.test.ts`, `frontend/src/features/sheets/print/SheetPicker.test.tsx`, `backend/tests/unit/api/test_asn_sheet_entry_points_guard.py`

**Interfaces:**
- Consumes: Task 23 `Sheet.asn`. Produces: `GET /api/v1/asn/sheets?type=<key>` (print scope) listing ASN-tagged active sheets of a type with `AsnSheetRow(code, free_cells: int, total_cells: int, last_printed_at)`; fillers skip `asn` sheets; every explicit-target entry point (sheet print route, inbox sheet print with an explicit sheet, the print page, and any route of `routes/sheets.py` that prints onto a sheet code) refuses an ASN sheet with 409 `sheet_reserved_for_asn` (one registered code, fixed text); hand marks on an ASN sheet stay allowed (marking a cell by hand does not print a label onto it). A route-enumeration guard keeps a later entry point from slipping through.

- [ ] **Step 1: Write the failing tests:** `test_grocy_filler_skips_asn_sheets`, `test_inbox_sheet_plan_skips_asn_sheets`, `test_explicit_target_asn_sheet_refused_on_the_sheet_print_route`, `test_explicit_target_asn_sheet_refused_on_the_inbox_sheet_route`, `test_refusal_is_one_registered_code_with_fixed_text`, `test_hand_mark_on_an_asn_sheet_is_allowed`, `test_every_route_taking_a_sheet_code_refuses_asn_sheets_or_is_allowlisted` (the guard reads the app's **OpenAPI document**: it selects every operation with a path or query parameter named `code`/`sheet_code`/`sheet`, **and** every operation whose request-body schema (resolved through `$ref`, including nested objects and arrays) has a property named `sheet_code`, `sheet` or `sheet_id`, so the inbox and sheet print routes that take the code in a body are caught; it requires each to be either covered by the refusal test matrix or on an explicit allowlist of read and hand-mark routes; adding a route without either fails the test), `test_new_asn_route_without_require_print_fails_the_route_auth_guardrail`, `test_asn_sheet_listing_shows_only_asn_sheets_of_the_type_with_free_cells`, `test_listing_requires_print_scope`, `test_create_sheet_locked_sets_asn_flag`, `test_sheet_rows_carry_the_asn_flag`; frontend: `the sheet chooser hides ASN sheets`, `the print page never offers an ASN sheet`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests, each failing for its row: add a throwaway route whose **request body** has a `sheet_code` field and no refusal (the enumeration guard fails; a path-parameter-only guard would pass); remove the filter from `choose_grocy_sheet` (`test_grocy_filler_skips_asn_sheets` fails alone); remove the refusal from the inbox route only (the inbox test fails, the sheet-print test stays green); unregister the code (`test_refusal_is_one_registered_code_with_fixed_text` and the guardrail fail).
- [ ] **Step 5: ADR 0084** (owner side): one decision, a sheet printed by the ASN job is tagged and never receives other labels (the refusal on every explicit target, hand marks allowed); `Related: 0053, 0054`; register D75. **Step 6: Docs** `using/asn-labels.md` (en, de): ASN sheets are kept apart. **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(sheets): ASN-tagged sheets (1.9.0 P4, #151)`.

---

### Task 26: ASN reservations follow every cell settlement

**Files:**
- Create: `backend/app/asn/settle.py`
- Modify: `backend/app/sheets/outcome.py` (`_settle_locked`, the one function every settle path calls: `SheetCellsOutcome._apply`, `sweep_orphan_reservations`, `sweep_reservations`, `release_job_cells`), `backend/app/sheets/reservation.py` (`release(session, job_id)`, the path after a failed queue submission), `backend/app/repositories/sheets.py` (`delete_sheets`, used by `purge_discarded` and `_purge_selection`), `backend/app/sheets/sheet_service.py` (`resolve_cells`, `resolve_all_cells`, `_settle_unconfirmed`, `unmark_cells`, `discard_sheet`), `backend/app/api/routes/jobs.py` (`release_cells` path)
- Test: `backend/tests/unit/asn/test_settle.py`, `backend/tests/unit/sheets/test_asn_outcome.py`

**Interfaces:**
- Produces: `SettleCause = Literal["job_outcome", "queue_rejected", "hand_resolve", "sheet_discarded"]` and `_settle_locked(session, decisions, jobs, *, actor, cause: SettleCause = "job_outcome")` (the existing parameter names and `actor` stay, only `cause` is added; the four callers in `outcome.py` and the `sheet_service` paths are updated in this task): every caller states why it settles (the job paths pass `job_outcome`, `reservation.release` passes `queue_rejected`, the `sheet_service` hand paths pass their own), so a hand resolve to `free` is distinguishable from a job that never started; `async def settle_asn_reservations(session, cell_changes: Sequence[SettledCell], cause: SettleCause) -> None` called **from inside `_settle_locked`**, in the same transaction, for every cell with source `paperless-asn` (the reservation is found by (sheet_id, cell_no) from the row `asn_reservations`, not by `ref`, because the same integer can exist in two connections). Mapping, stated once: cell outcome `used` -> reservation `printed`; `unconfirmed` -> `printed` (kept); `free` with cause `job_outcome` of a job that never started (`_possibly_printed` false) or with cause `queue_rejected` (`reservation.release`: the queue never got the job, nothing printed) -> the `pending` reservation is deleted (number free); `free` of a job that possibly printed, and every `hand_resolve` and `sheet_discarded` cause (`unmark_cells` removes hand marks only, never a printed ASN cell, so it has no cause) -> the reservation stays `printed` and shows in the stale list (the number is never silently freed; only the confirmed release of Task 27 frees it). Purging a discarded sheet (`delete_sheets`) never deletes reservations: it sets their `sheet_id` to null and keeps `sheet_code` and `cell_no`, so the stale list still names the sheet.

- [ ] **Step 1: Write the failing tests, one per settle path:** `test_outcome_apply_completed_sets_printed`, `test_outcome_apply_unconfirmed_keeps_printed`, `test_outcome_apply_failed_before_start_deletes_pending`, `test_sweep_orphan_reservations_follows_the_same_mapping`, `test_sweep_reservations_unconfirmed_job_keeps_the_number`, `test_release_job_cells_before_start_deletes_pending`, `test_release_job_cells_after_possible_print_keeps_printed`, `test_hand_resolve_to_free_keeps_the_number_printed`, `test_resolve_all_cells_keeps_numbers_printed`, `test_discard_sheet_keeps_all_its_numbers_printed`, `test_reservation_release_after_failed_queue_submission_deletes_pending_reservations` (`reservation.release`), `test_purge_of_a_discarded_sheet_keeps_reservations_and_the_stale_list_shows_the_sheet_code`, `test_settle_cause_distinguishes_hand_resolve_from_never_started_job` (same cell outcome `free`, two causes, opposite results), `test_cell_and_reservation_never_disagree_after_any_path` (property-style: every path ends with a state pair from the allowed table), `test_non_asn_cells_are_untouched`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the hook inside `_settle_locked` and call it from the `sheet_service` functions that settle without it today (they use `_settle_locked` where they can; where they write cells directly the same function is called before the cell write). **Step 4: Run.** PASS. Counter-test, as the finding asked: call the settlement from `SheetCellsOutcome._apply` only; the sweep, release, hand-resolve and discard tests fail while the `_apply` tests stay green (record that in the commit body). Further counters: drop the `cause` argument so both kinds are treated alike (`test_settle_cause_distinguishes_hand_resolve_from_never_started_job` fails); skip the hook in `reservation.release` (its test fails alone); delete reservations in `delete_sheets` (the purge test fails). A second counter: free the number on a hand resolve; `test_hand_resolve_to_free_keeps_the_number_printed` fails alone.
- [ ] **Step 5: Commit** `feat(asn): reservations follow every cell settlement (1.9.0 P4, #151)`.

---

---

### Task 27: ASN numbers API (counts, free ranges, stale list, mark lost, release)

**Files:**
- Create: `backend/app/asn/service.py`
- Modify: `backend/app/api/routes/asn.py` (created in Task 25), `backend/app/schemas/asn.py` (created in Task 24), `backend/app/main.py`, `backend/app/api/error_handlers.py` (fixed codes), `website/src/content/docs/using/asn-labels.md` (create) and `de/…`
- Test: `backend/tests/integration/api/test_asn_numbers.py`

**Interfaces:**
- Consumes: Tasks 22–26. Produces: `GET /api/v1/asn/numbers?connection=&series=&mode=fill_gaps|continue&count=` (print scope; counts and ranges are those of the series' range, the assigned set is read per connection) answering `AsnNumbers(counts: {assigned, printed, lost, free}, free_ranges: str, stale: list[StaleNumber(number, sheet_code, cell, days)])`; `POST /api/v1/asn/connections/{connection}/numbers/{number}/lost` (print scope; audited); `POST /api/v1/asn/connections/{connection}/numbers/{number}/release` with body `{"confirm_label_destroyed": true}` (print scope; audited); a stale reservation is one in `printed` not seen for `asn_stale_days`. Errors: `integration_lookup_failed` 502 (Paperless unreachable; fixed text), `asn_too_many_documents` 422, `asn_release_needs_confirmation` 422, `asn_number_not_found` 404, `asn_series_not_found` 404.

- [ ] **Step 1: Write the failing tests:** `test_counts_of_four_sets_for_one_series_range`, `test_counts_are_per_connection`, `test_free_list_for_each_mode`, `test_stale_list_shows_sheet_and_cell_after_days`, `test_mark_lost_removes_number_for_good`, `test_release_without_confirmation_is_422_asn_release_needs_confirmation`, `test_release_with_confirmation_frees_number_and_sets_released_confirmed`, `test_lost_and_release_write_audit_entries`, `test_paperless_down_is_502_fixed_text_and_nothing_changes`, `test_paperless_over_cap_is_422`, `test_read_and_inbox_scopes_refused`, `test_lost_and_release_network_and_db_error_paths_leave_state_unchanged`, `test_continue_free_list_reads_only_the_highest_row_even_over_the_cap`, `test_lost_number_never_in_later_free_list`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: skip the checkbox check in the API (the 422 test fails alone); free the number on `lost` (`test_mark_lost_removes_number_for_good` fails); read the full assigned set for `continue` (`test_continue_free_list_reads_only_the_highest_row_even_over_the_cap` fails).
- [ ] **Step 5: Docs** `using/asn-labels.md` (en, de): the number sets, stale list, lost vs release. **Step 6:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(asn): numbers, mark lost and confirmed release (1.9.0 P4, #151)`.

---

### Task 28: ASN preview and job through the page-job machinery

**Files:**
- Create: `backend/app/asn/job.py`, `backend/app/asn/labels.py`
- Modify: `backend/app/api/routes/asn.py`, `backend/app/sheets/print_service.py` (cell source `paperless-asn`, ref = number), `backend/app/api/routes/jobs.py` and `backend/app/sheets/reservation.py` (the retry path of a failed ASN page job), `backend/app/api/routes/info.py` (`compute_features`: `asn`), `backend/app/api/error_handlers.py`, `website/src/content/docs/using/asn-labels.md` and `de/…`
- Test: `backend/tests/integration/api/test_asn_job.py`, `backend/tests/unit/asn/test_asn_labels.py`

**Interfaces:**
- Consumes: Tasks 22–27, `SheetWriteLock`, `create_sheet_locked(asn=True)` (Task 25), `reserve(...)` in `sheets/reservation.py` for the first placement (`reserve_exact` is the retry path with explicit cells; the signatures are read at execution and the job uses the planner path), `SheetCellsOutcome` and the settlement hook of Task 26, `lookup_gate()`. Produces: `POST /api/v1/asn/preview` and `POST /api/v1/asn/jobs` (print scope; body `AsnJobRequest(connection: str, series: UUID, sheet_type: str, printer_id: UUID, mode: Literal["new","use_up"], sheet_id: UUID | None, count: int | None, complete: bool, number_mode: Literal["fill_gaps","continue"])`); `def asn_label(connection: ConnectionView, series: AsnSeries, number: int) -> LabelData` (QR payload and text are `asn_text(prefix, marker, number, padding)`, so they start with the instance prefix; rendered locally). Order inside a job (no write lock is held across a Paperless read): (1) read Paperless (assigned set for `fill_gaps`, only the highest row for `continue`) under a gate slot; (2) take `SheetWriteLock`; (3) recompute the hub-side sets (`held_numbers`), pick the numbers, create the new ASN sheet if the mode is `new` (with its ID cell) and insert the `pending` reservations and cells in one transaction; (4) release the lock. A changed set between preview and job (checked in step 3 against the previewed numbers) returns a fresh preview, never a silent renumbering. Retry (`POST /api/v1/jobs/{id}/retry` clones a failed page job and re-reserves its cells with `reserve_exact` from the stored payload): for a job with `paperless-asn` cells the retry first re-inserts the job's numbers as `pending` reservations **under `SheetWriteLock`, in the same transaction as `reserve_exact`**, and is an **upsert per (job_id, number)** (a row of the same job is reused, a row held by another job fails with the fixed 409 `asn_number_taken`, nothing reserved; a job that failed after start leaves `unconfirmed` cells, which `reserve_exact` already refuses); no other job can take the numbers between the re-insert and the cell reservation. Promotion to `printed` and deletion on a definite "nothing printed" are Task 26's settlement; `FEATURES["asn"]` is computed in `compute_features` (a connected Paperless connection and at least one page printer).

- [ ] **Step 1: Write the failing tests:**
  - Behaviour (spec 14): `test_use_up_sheet_with_40_free_cells_prints_40_consecutive_free_numbers_and_marks_full`, `test_new_sheet_partly_50_prints_50_leaves_139_free_l4731rev`, `test_new_sheet_complete_prints_189`, `test_use_up_offers_only_asn_sheets_of_chosen_type`, `test_cells_carry_source_paperless_asn_and_the_number`, `test_printer_list_holds_page_printers_only`, `test_sheet_types_without_allow_qr_are_refused`, `test_new_sheet_is_created_with_asn_flag_and_its_id_cell`.
  - Numbers: `test_continue_reads_only_the_highest_row_and_works_over_the_100000_cap` (request assertion: one descending row, no full document list), `test_fill_gaps_over_the_cap_fails_with_too_many_documents_before_any_reservation`, `test_preview_names_numbers_count_and_open_tail` (`ASN00107, 00112, 00118–00121, then from 00461`).
  - Outcomes (through the Task 26 settlement): `test_failed_before_any_page_leaves_numbers_free`, `test_cancelled_before_start_leaves_numbers_free`, `test_completed_job_records_numbers_with_sheet_and_cell`, `test_unconfirmed_job_keeps_all_numbers`, `test_partly_printed_job_keeps_all_numbers`, `test_number_later_in_paperless_counts_as_assigned_and_closes_reservation_as_seen`.
  - Concurrency/safety: `test_two_concurrent_jobs_never_share_a_number` (both jobs succeed with disjoint sets: the primary key would otherwise turn the race into an `IntegrityError`, which the test treats as failure), `test_no_write_lock_is_held_during_the_paperless_read` (a slow fake Paperless does not block a sheet write), `test_changed_set_between_preview_and_job_returns_fresh_preview_not_renumbering`, `test_paperless_down_blocks_job_start_with_fixed_text`, `test_no_qr_is_fetched_from_an_external_service` (network guard), `test_asn_label_text_and_qr_are_instance_prefix_marker_and_padded_number`, `test_job_in_exhausted_series_fails_before_any_reservation_with_fixed_text`, `test_job_takes_numbers_only_inside_the_series_range`, `test_two_series_on_one_connection_do_not_share_a_number`, `test_same_integer_in_two_connections_is_reserved_independently`, `test_job_db_error_and_printer_error_paths_release_pending_numbers`, `test_retry_reinserts_pending_reservations_before_reserving_cells`, `test_retry_fails_with_asn_number_taken_when_another_job_took_a_number_meanwhile`, `test_retry_is_idempotent_per_job_and_number` (a `pending` row for the same (connection, number) and the same `job_id` already exists: the re-insert upserts it, no duplicate row, no `IntegrityError`; a row with another `job_id` gives `asn_number_taken`), `test_concurrent_job_cannot_take_the_numbers_between_retry_reinsert_and_cell_reservation` (concurrency test: a second job is started at that point and must pick other numbers), `test_features_asn_true_when_paperless_connected_and_page_printer_exists`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** as ordered above; label size scales the text to its length; numbers are fixed when the job is created. **Step 4: Run.** PASS. Counter-tests, one per row: hold the lock across the Paperless read (`test_no_write_lock_is_held_during_the_paperless_read` fails alone); remove the lock around allocate-and-insert and drop the unique key in the test database (`test_two_concurrent_jobs_never_share_a_number` fails by a shared number; with the key kept, by the `IntegrityError` the test forbids); read the full list for `continue` (`test_continue_reads_only_the_highest_row_and_works_over_the_100000_cap` fails); skip the range filter (`test_job_takes_numbers_only_inside_the_series_range` fails); re-insert the retry's reservations with a plain insert (`test_retry_is_idempotent_per_job_and_number` fails alone); re-insert outside the lock (`test_concurrent_job_cannot_take_the_numbers_between_retry_reinsert_and_cell_reservation` fails); retry without re-inserting (`test_retry_reinserts_pending_reservations_before_reserving_cells` fails).
- [ ] **Step 5: Hardware.** Print one L4731REV sheet partly (calibration applied); record in `print-feasibility.md`. V2 stays open until the calibration sheet decides it. **Step 6: Docs** `using/asn-labels.md`: the job. **Step 7:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(asn): ASN label job on numbered sheets (1.9.0 P4, #151)`.

---

---

### Task 29: ASN prefix check badge

**Files:**
- Modify: `backend/app/api/routes/asn.py`, `backend/app/schemas/asn.py`
- Test: `backend/tests/integration/api/test_asn_prefix_check.py`

**Interfaces:**
- Consumes: Task 21 outcome (3), Task 22 `barcode_prefix`. Produces: `GET /api/v1/asn/connections/{connection}/prefix-check` (print scope) answering `{configured: str, expected: str | None, state: "match" | "mismatch" | "cannot_be_checked"}`; `cannot_be_checked` is the answer when Paperless exposes no prefix.

- [ ] **Step 1: Write the failing tests:** `test_match`, `test_mismatch_names_both_values`, `test_cannot_be_checked_when_no_prefix_readable`, `test_paperless_down_is_502_fixed_text`, `test_requires_print_scope`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`); commit `feat(asn): prefix check (1.9.0 P4, #151)`.

---

### Task 30: ASN frontend: job, numbers, label (P4-7a/b/c)

**Files:**
- Create: `frontend/src/features/asn/AsnJobPage.tsx`, `AsnNumbersPage.tsx`, `AsnLabelMap.tsx`, `api.ts`, `ReleaseDialog.tsx`
- Modify: `backend/tests/e2e_app.py` (two fake **Paperless HTTP servers** on loopback, each with its own token and its own invented ASN list, registered as the `default` connection and a second connection; seeded ASN-tagged sheets; extends Task 11), `frontend/src/app/router.tsx`, navigation, `frontend/src/features/settings/integrations/tabs.ts` (Paperless gets a link to the ASN page; settings show prefix, padding, stale days)
- Test: `frontend/src/features/asn/AsnJobPage.test.tsx`, `AsnNumbersPage.test.tsx`, `frontend/e2e/asn.spec.ts`

**Interfaces:**
- Consumes: Tasks 24–29. Produces: job page with the series picker first (series with connection, range and next free number, a used-up range disabled with its reason; P4-7d `picker`), then page printers only, sheet type with `allow_qr`, use up / new, complete / partly with a count field, fill gaps / continue, preview that names numbers, count and end, prefix badge of the chosen connection, prefix, marker and padding read-only with link to Settings), numbers page (overview of the sets, stale list with "Mark lost" as the plain button and "Release" as the quiet one with the confirmation checkbox "I have destroyed the old label"), label page with the 7 × 27 sheet map.

- [ ] **Step 1: Load design skills;** open `p4-07d-asn-series.html` (`picker`) and `p4-07a-asn-job.html` (`new-partly` keyboard shot, `new-complete`, `use-up`, `continue`, `down`), `p4-07b-asn-numbers.html`, `p4-07c-asn-label.html`.
- [ ] **Step 2: Write the failing tests:** `the series picker shows connection, range and next free number`, `a used-up series is disabled with its reason`, `changing the series re-requests the preview and numbers`, `the preview names the numbers and where the job ends`, `use up lists only started ASN sheets of the chosen type`, `Release stays disabled until the checkbox is ticked`, `Mark lost needs no confirmation`, `Paperless down shows the calm message and disables Start`, `the count field and Start stay visible on 390x420 with the keyboard open` (e2e), `prefix badge states cannot be checked and asks for confirmation on first print`, `printer list shows page printers only`, `the numbers page filters by connection and series`, `paperless appears once in the settings overview and as no item page`; the `/info`-driven helper of Task 11 picks up `paperless` without further test edits.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on the Task 11/30 fakes (two Paperless hosts). PASS; screenshots 1280/390, light/dark, keyboard shot. **Step 6:** i18n; docs `using/asn-labels.md` (screens); commit `feat(frontend): Paperless ASN job and numbers pages (1.9.0 P4, #151)`.

---

### Task 31: Connections and series settings UI (P4-7d)

**Files:**
- Create: `frontend/src/features/settings/integrations/PaperlessConnections.tsx`, `SeriesTable.tsx`, `SeriesEditor.tsx`, `frontend/src/features/asn/seriesDraft.ts`
- Modify: `backend/tests/e2e_app.py` (the second connection's fake server is created through the API in the spec, not preseeded), `frontend/src/features/settings/integrations/ConnectionTab.tsx` (Paperless renders the connection list instead of the single form), `tabs.ts`, `frontend/src/features/settings/api.ts`
- Test: `frontend/src/features/settings/integrations/PaperlessConnections.test.tsx`, `frontend/src/features/asn/seriesDraft.test.ts`, `frontend/e2e/asn-series.spec.ts`

**Interfaces:**
- Consumes: Task 24 routes. Produces: connection list (name, prefix, probe badge, edit, test connection, add connection) with the series table under each connection (name, marker, range, digits, "Looks like" text) and the editor with client-side mirrors of the server rules (`validateSeries(candidate, existing): {marker?: string; range?: string}` in `seriesDraft.ts`; the server stays the authority); saves with the page's Save bar and takes part in the unsaved-changes guard; admin only.

- [ ] **Step 1: Load design skills;** open `p4-07d-asn-series.html` views `settings` and `editor`; the mockup needs the operator's approval before this task starts.
- [ ] **Step 2: Write the failing tests:** `seriesDraft: a marker with a digit is flagged`, `seriesDraft: an overlapping range on the same connection is flagged and names the other series`, `seriesDraft: the same range on another connection is fine`, `the connection list shows each connection with its own prefix and probe state`, `adding a connection seals the token field and never shows it again`, `changing the address demands the token again`, `Looks like shows the label text for the 107th number`, `the server error asn_series_overlap is shown on the range field`, `leaving with an unsaved series edit asks first`, `non-admins see no series settings`, `the series editor fields stay visible on 390x500 with the keyboard open` (e2e).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run** unit and e2e on the two fake Paperless HTTP servers of Task 30. PASS; screenshots 1280/390, light/dark, keyboard shot.
- [ ] **Step 6:** i18n; docs `paperless.md` (settings screens, en, de); commit `feat(frontend): Paperless connections and series settings (1.9.0 P4, #151)`.

---

### Task 32: Integrations index and README docs sweep for the new integrations

**Files:**
- Modify: `website/src/content/docs/integrations/index.md` and `de/…`, `README.md` (integration list, roadmap lines), `docs/learnings/print-feasibility.md` (confirm entries from Tasks 19 and 28)
- Test: `pnpm -C website check:openapi`, `check:parity` and `build`

**Interfaces:**
- Consumes: all earlier docs. Produces: the integrations index lists Kept (read-only integration) and Paperless (ASN labels, not a lookup source); README feature list and 1.9.0 roadmap line match the shipped package.

- [ ] **Step 1: Write the check** `test_integration_index_lists_every_registered_integration` in `backend/tests/unit/test_docs_integrations_index.py`: for each name in `CAPABILITIES`, the en and de index pages mention it.
- [ ] **Step 2: Run.** Expected: FAIL for `kept` or `paperless` if the pages do not name them. **Step 3: Edit** the pages. **Step 4: Run.** PASS; run `pnpm -C website check:openapi`, `pnpm -C website check:parity` and `pnpm -C website build` (the link validator runs in the build).
- [ ] **Step 5: Commit** `docs: integration index and README for P4 (1.9.0)`.

---

### Task 33: Ship gate: whole-branch review and the external bot gate

**Files:**
- Modify: the P4 pull request (description, review replies); fixes land as commits on `feat/1.9.0-p4`
- Test: none new (every finding is fixed with a test in its own task's area)

**Interfaces:**
- Produces: a clean whole-branch review and a clean bot gate before the milestone merge. The 6-phase `security-audit` does **not** run in this package: by the operator's rule it runs once at the 1.9.0 release (not at each merge into the milestone branch), and the image proxy (SSRF class) and the web UI parts (cookies, CSP, service worker, the dynamic browser check) are explicitly on that release audit's list. The interim review below is not a substitute for it.

- [ ] **Step 1: Whole-branch review** by one reviewer with the whole repository (not only the diff) under four lenses: (1) taint: can a caller-supplied secret, a person name or an integration address reach a response, log line or error text; (2) outcome: run the search, details, image, location and ASN routes and compare the output with its description; (3) unchanged dependencies: `StoreBoundPlugin`, the settle path, the sheet write lock; (4) runtime and timing: deadlines, gate slots, the two concurrent ASN jobs. Include the "universality claims" grep (every statement that something is the single path, checked against every caller) and the "later" promises grep (`noch nicht`, `not yet`, `entsteh`, `folgende`, README and ADR text that Kept and Paperless make false).
- [ ] **Step 2: Fix every finding** (Critical, Important and Minor) in this round, each with its test and counter-test; nothing is parked or collected into an issue.
- [ ] **Step 3: Bot gate.** Open or update the PR, then wait for CI and for the Codex review on the exact head commit (request it with a PR comment; wait for the review of that SHA, not an earlier one; no hand-made polling loop); Codex and Copilot reviews are read, every finding is verified against the code, fixed, and a re-review is requested after each fix round (`@codex review`).
- [ ] **Step 4: Run** the CI of the PR to green (full suite, coverage, `check:openapi`, `check:parity`, the lockfile and image jobs). Read any red job from its CI log and reproduce only the affected tests locally.
- [ ] **Step 5:** note in the PR that the security audit is scheduled for the release; no commit unless fixes were made (then `fix: <finding>` commits with their tests).

---

---

### Task 34: Package ADR reconciliation and issue closing

**Files:**
- Modify: `docs/decisions/README.md` (index consistency), the P4 PR description (table), issues #28, #244, #242, #236, #343, #173, #151
- Test: `backend/tests/unit/test_adr_index.py` and `backend/tests/unit/test_decision_register.py` (the existing guards, run unchanged)

**Interfaces:**
- Produces: the reconciliation table in the P4 PR (decision → source → ADR/register row), no missing record.

- [ ] **Step 1: Build the table** from the spec sections 5–10, the plan's ADR tasks and the maintainer rulings of 2026-12-15:

| Decision | Source | Record |
|---|---|---|
| Integrations are listed in one capability table; Paperless is an asn-only entry | spec 5.1 | ADR 0077, D68 (Task 1) |
| Integration images go through a hub proxy with the SSRF limits and the cache | spec 7, 15 | ADR 0078, D69 (Task 2); `Related: 0046, 0074`, 0046 untouched |
| Search across integrations answers partial results as data, `exact` is a list | spec 5.3 | ADR 0079, D70 (Task 7) |
| Person names hidden by default per integration | spec 6.2 | ADR 0080, D71 (Task 8) |
| Kept is a read-only integration with three label kinds | spec 9 | ADR 0081, D72 (Task 18) |
| ASN numbers come from four sets, unique by (connection, integer), outcome rules | spec 10.2 | ADR 0082, D73 (Task 23) |
| Paperless connections and ASN series (operator decision 2026-12-15) | spec 10.7 | ADR 0083, D74 (Task 24) |
| ASN-tagged sheets take only ASN labels, refusal on every explicit target | spec 10.1 | ADR 0084, D75 (Task 25) |
| Details endpoint separate from `LookupResult` | spec 11, 17 | "none needed": an implementation choice, reason stated |
| Spoolman, Grocy, Snipe-IT, Kept read paths stay GET-only | spec 2, 9 | covered by ADR 0081 and the GET-only tests |

- [ ] **Step 2: Check** every ADR is `Accepted`; no merged ADR text was edited (`git diff origin/milestone/1.9.0 -- docs/decisions/0046-*` and every other pre-existing ADR is empty); index and register rows exist and match the table; ADRs, register rows and code comments cite only public register labels (a grep for `D2`, `D10`, `D12`, `D19`, `D25` finds them only as "milestone decision D<n>"); run `pytest backend/tests/unit/test_adr_index.py backend/tests/unit/test_decision_register.py -v`. Expected: PASS.
- [ ] **Step 3: README and roadmap check:** the README feature list and roadmap name P4's seven issues as shipped; the milestone design's P7 list keeps #473, #437, #333 (spec header); fix any drift in the same commit.
- [ ] **Step 4: Issues.** For each of the seven issues tick every done box, then run the open-box count command from Global Constraints; it must print `0` before closing. Close with the closing checklist of the repo (docs updated, PR linked).
- [ ] **Step 5: Commit** `docs: P4 ADR reconciliation (1.9.0)` and post the table in the PR.

---

## Self-review notes (not tasks)

- Spec coverage: sections 5 (Tasks 1, 4-7), 6 (8, 9, 16), 7 (2, 3), 8 (10, 17), 9 (18-20), 10 (21-31), 10.7 (22-24, 28, 30, 31), 11 (OpenAPI and schema regeneration in every API task), 12 (11-17, 20, 30, 31), 13 (Global Constraints and Review Focus), 14 (tests per task), 15 (ADRs in Tasks 1, 2, 7, 8, 18, 23, 24, 25; reconciliation in Task 34), the ship gate in Task 33.
- Spec gaps and decisions found while planning (also in the report): the plan keeps `exact` as a list and the spec text is corrected; Paperless needs a static capability entry because it is not an `IntegrationPlugin`, and its `/info` `configured` comes from the settings store; the spec's 10.2 "one row per number and prefix" is replaced by one row per (connection, number); P2 stores one set of `integrations.paperless.*` keys per integration, so that set is the connection `default` and further connections live in `paperless_connections` with a sealed token; manual prints into an ASN sheet are refused with `sheet_reserved_for_asn` (reviewer accepted, one code on every explicit target, hand marks stay allowed); the Kept REST API shape, the Grocy picture route and the Snipe-IT sub-location hierarchy are settled in spikes inside Tasks 18, 5 and 10; the image-proxy ADR is a new ADR with `Related: 0046, 0074` and no Supersedes, 0046 is untouched.
