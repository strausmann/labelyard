<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P3 Print Inbox and Rule Set Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the browser-local cart with a server-side print inbox shared by every device, and route every
incoming label (Grocy's label webhook first) through one central, ordered rule set that decides print now, park or
skip.

**Architecture:** Backend first, in the order of the spec's section 16. A new `app/inbox/` package holds the line
store, idempotency, freshness resolution, claims, the rule engine and the execution of decisions; thin route modules
expose it. The Grocy label route keeps its token, limits and errors and only swaps its middle for
extract, evaluate, resolve, execute. The sheet and tape print paths are reused (`print_service`, `dispatch_batch`),
not copied. Frontend: the cart page becomes the Print inbox page over a TanStack Query list kept current by an SSE
channel, plus a rules area under Settings.

**Tech Stack:** FastAPI, SQLModel, Alembic, SQLite, pydantic, Pillow, httpx/respx, pytest; React 19, TanStack Router
1.170 and Query, Lingui 6, Tailwind, react-aria-components, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-13-p3-print-inbox-design.md` (approved, section 20: "Cart" is renamed
"Print inbox" / "Druck-Eingang", route `/inbox`, `/cart` and `/cart?sheet=` redirect).
**Also binding:** `docs/superpowers/specs/2026-12-09-milestone-1.9.0-design.md` (D1, D21 to D23, D25, section 6).
**Mockups:** `docs/designs/1.9.0/` P3-1 to P3-11 (approved 2026-12-13); UI tasks build to the PNGs named in them.
**Style example:** `docs/superpowers/plans/2026-12-12-p2-integration-settings.md`.

## Global Constraints

- Work on branch `feat/1.9.0-p3` off `milestone/1.9.0` (P2 is merged there); one PR into `milestone/1.9.0`, tasks
  reviewed one by one inside it. This plan file ships on its own docs branch.
- English prose in every repo artifact (code, comments, docs, tests, fixtures, commit messages); no real hostnames,
  addresses or personal data. Commits: Conventional Commits, `Refs #27`, author `projects@strausmann.ch`, **no Claude
  trailers**; stage explicit paths, never `git add -A`; run `git status --short` before each commit.
  Commit command: `git -c user.email=projects@strausmann.ch -c user.name="Björn Strausmann" commit -m "..."`.
- Every UI string goes through Lingui with an English source and a German translation with real umlauts
  (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile` strict passes). "Cart" becomes "Print inbox" ("Druck-Eingang")
  in titles, navigation, the header icon's label, notifications and docs; counts use `plural`.
- Design skills for every UI task: `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`;
  `break-ui` where long names and many lines matter; the final UI task adds `impeccable:impeccable`. Mobile is
  designed and checked with the on-screen keyboard open (Playwright short viewport, e2e Task 29). Inputs are 16 px.
- Migrations: one Alembic chain, strictly `20261213i1` (M-a), `i2` (M-b), `i3` (M-c), `i4` (M-d) after head
  `20261203s1`, never two open at once. Each has an upgrade/downgrade test on a populated database through
  `tests.helpers.db_1_7_1.migrate`, and `tests/db/test_alembic_consistency.py` stays green.
- Every new route prefix (`/api/v1/inbox`, `/print-rules`, `/admin/webhook-calls`) joins the envelope-with-field-paths
  handler (`app/api/error_handlers.py`) and is covered by `test_route_auth_coverage_guardrail.py`.
- Secrets, tokens, idempotency keys and request bodies never appear in a log line, an error message, an SSE event or
  the call log; log line ids and app names through `app.sheets.text.log_value`.
- Tests: TDD, test before code. Every mutation path covers happy path, upstream error and network error. Every
  regression test is run once against the unfixed code (counter-test) and the task says what to break and why it goes
  red. Locally run only lint, typecheck, the changed or new test files and the counter-tests; the full suites run in CI.
- After every backend API change: `cd frontend && pnpm gen:api` and commit `src/api/schema.gen.ts`. The P3 settings
  keys have no environment variable, so `backend/.env.example` stays unchanged (`test_env_example_matches_settings`
  proves it); docs and the website change in Task 31.
- Mutation commands per area: backend `cd backend && pytest <files> -q`, `ruff check <files>`,
  `ruff format --check <files>`, `mypy app/<package>`; frontend `cd frontend && pnpm vitest run <files>`,
  `pnpm lint`, `pnpm typecheck`.
- ADR files are written by the controller (owner side) before the merge, not by task agents: Task 32.

## Review Focus

1. **Two devices print the same lines at once.** One print wins, the other answers `409 inbox_item_printing`, the
   lines are printed once (Task 9 `test_second_claim_of_the_same_lines_is_refused`, Task 11
   `test_two_prints_of_the_same_lines_print_once`).
2. **A retried or double-clicked webhook.** The same idempotency key is one line, the same key with another body is
   `409`, and a repeat of a parked Grocy body within 10 s parks once (Task 6 `test_same_key_twice_is_one_line` and
   `test_two_parallel_requests_with_the_same_key_make_one_line`,
   Task 15 `test_repeated_parked_body_within_ten_seconds_parks_once`).
3. **Hostile or huge upstream text** (markup, NUL, right-to-left marks, 500-character names, emoji): stored bounded,
   never a 500, rendered as text only (Task 6 `test_hostile_text_is_stored_bounded_and_listed_as_text`, Task 19
   `renders upstream text as text everywhere`).
4. **An odd Grocy body** (not JSON, a JSON array, unknown or missing code, missing name field, wrong type): never
   parks, never 5xx, a missing property never falls into a rule (Task 12 `test_missing_property_never_matches`,
   Task 15 `test_content_errors_never_park`).
5. **The 500-label boundary with copies.** 499 labels plus a 2-copy line is `409 inbox_full` with nothing stored,
   exactly 500 fits, a merge clamps copies at 10 (Task 3 `test_limit_counts_labels_at_the_boundary`,
   `test_merge_clamps_copies_at_ten`).

## Handed to later packages

- **P5 (#410):** `native_size_px(medium_key, ...)` of spec 6.3 and its use for `image_size_mismatch` (for tape and roll
  only the cross-feed side is fixed; `print_area_dots` lives in `app/models/tape.py`, not in `schemas/tape_geometry.py`),
  the image print path, `IMAGE_PRINTERS`, `GET /printers` native sizes, cut per job (`CUT_VALUES`).
- **P5 and P6** only add entries: sources to `RULE_SOURCES`, `catalogue` to `LAYOUT_KINDS`, writers through `add_label_line`
  and `add_image_line`.

---

## File Structure

| Area | Files (new unless marked) |
|---|---|
| Models | `backend/app/models/inbox.py` (`InboxItem`, `InboxImage`, `InboxIdempotency`, `InboxState`, later `InboxRefresh`, `InboxRefreshItem`), `models/rules.py` (`IntegrationPrintDefault`, `PrintRule`), `models/webhook_call.py`; modify `models/__init__.py`, `models/job.py` (`data_source`) |
| Inbox package | `backend/app/inbox/`: `layouts.py`, `images.py`, `service.py`, `idempotency.py`, `events.py`, `lookup.py`, `resolve.py`, `claims.py`, `sheet_plan.py`, `refresh.py`, `expiry.py`, `sources.py`, `rules.py`, `execute.py`, `legacy_grocy.py` |
| Routes | `backend/app/api/routes/inbox.py`, `inbox_print.py`, `inbox_sheet.py`, `inbox_refresh.py`, `print_rules.py`, `webhook_calls.py`; modify `grocy_label.py`, `events_v1.py`, `notices.py`; register in `app/main.py` |
| Cross-cutting | `app/auth/dependencies.py`, `scope_deps.py`, `app/api/webhook_call_log.py` (middleware), `app/services/print_service.py` and `batch_dispatch.py` (item meta), `app/services/cleanup_task.py`, `app/settings_store/registry.py` and `store.py` |
| Frontend inbox | `frontend/src/features/inbox/` (`api.ts`, `selection.ts`, `migrate.ts`, `InboxPage.tsx` moved from `lookup/CartPage.tsx`, `InboxLine.tsx`, `InboxSheetSection.tsx`, `refresh/`), `features/lookup/cart.ts` rewritten behind the same `useCart` shape |
| Frontend settings | `features/settings/rules/` (`RulesPage.tsx`, `RuleEditor.tsx`, `RuleTester.tsx`, `ruleSummary.ts`), `features/settings/webhooklog/`, `features/settings/integrations/LabelsTab.tsx`, `Jobs` section |
| Docs | `website/src/content/docs/{,de/}using/print-inbox.mdx` (moved from `cart.mdx`), `integrations/{webhooks.md,grocy.mdx}`, `admin/api-keys.md`, `admin/upgrades/to-1-9-0.md`, `docs/decisions/` |

---

### Task 1: Scope `inbox` below `read`

**Files:**
- Modify: `backend/app/auth/dependencies.py` (`_SCOPE_HIERARCHY` :67, `_SCOPE_ORDER` :78, `Scope` :81, the effective-scope loop :337, `require_scope(required: ...)` :462), `backend/app/auth/scope_deps.py`, `backend/app/api/routes/auth_session.py:172-180`, `backend/app/cli.py:20`
- Modify: `frontend/src/features/settings/AccessKeys.tsx:21,65-92`, `frontend/src/api/schema.gen.ts` (regenerate)
- Test: `backend/tests/unit/auth/test_dependencies.py`, `backend/tests/unit/auth/test_scope_fail_closed.py`, `backend/tests/integration/api/test_auth_session.py`, `backend/tests/unit/test_brand_identity.py:221` (`cli._SCOPES == _SCOPE_ORDER` must stay true, `inbox` first in both), `frontend/src/features/settings/AccessKeys.test.tsx` (new)

**Interfaces:**
- Produces: `Scope = Literal["inbox","read","print","admin"]`; `_SCOPE_HIERARCHY` adds `inbox: [inbox]` and `inbox` to the lists of `read`, `print`, `admin`;
  `require_inbox = require_scope("inbox")`; `AuthContext.scope` stays one literal (an inbox-only key has `"inbox"`).
  No browser session ever has scope `inbox`; `SessionInfo.scope` (`auth_session.py:49`) is unchanged.

- [ ] **Step 1: Write failing tests.** `test_inbox_hierarchy` (read, print, admin satisfy `inbox`; `inbox` does not satisfy
  `read`); `test_inbox_only_key_gets_scope_inbox` (key `["inbox"]` on a `require_inbox` test route: `ctx.scope == "inbox"`;
  `["inbox","read"]` gives `read`); `test_inbox_key_is_refused_on_read_route` (403 `insufficient_scope`);
  `test_unknown_scopes_are_still_key_no_scopes` (`["bogus"]` gives 401); `test_inbox_key_cannot_sign_in` (`POST
  /api/v1/auth/session` with an inbox-only key: 403 `scope_too_low`, not `insufficient_scope`); `test_read_and_print_sign_in_unchanged`;
  `test_inbox_key_cannot_open_the_event_stream` (403); the equality assertion of `test_brand_identity.py:221` stays green with the new list.
  `AccessKeys.test.tsx`: the form offers a checkbox `inbox` with the help text "Can add items to the print inbox".
  Counter-tests: remove `"inbox"` from the order list at :337 and the inbox-only key answers 401 `key_no_scopes`
  (red for that reason); make sign-in keep validating `"read"` and the code becomes `insufficient_scope` (red).
- [ ] **Step 2: Run** `pytest tests/unit/auth tests/integration/api/test_auth_session.py tests/unit/test_brand_identity.py -q`; the new tests fail.
- [ ] **Step 3: Implement.** Add `inbox` to the hierarchy, the order list (lowest first) and both `Literal`s; sign-in
  validates with required `"inbox"` and then refuses `ctx.scope in ("inbox","read")` with `scope_too_low` (an
  inbox-only key therefore never reaches `insufficient_scope`); add `inbox` to `cli._SCOPES`; the frontend `SCOPES`
  gains `"inbox"` and the checkbox shows the help text.
- [ ] **Step 4: Run** the same files plus `pnpm vitest run src/features/settings/AccessKeys.test.tsx`; ruff, mypy `app/auth`; `pnpm gen:api`.
- [ ] **Step 5: Commit** `feat(auth): scope inbox below read (#27)`.

### Task 2: Migration M-a, inbox tables and `jobs.data_source`

**Files:**
- Create: `backend/app/models/inbox.py`, `backend/alembic/versions/2026_12_13_0001-20261213i1_inbox_tables.py`
- Modify: `backend/app/models/__init__.py`, `backend/app/models/job.py` (nullable `data_source`)
- Test: `backend/tests/integration/test_migration_20261213i1.py`, `backend/tests/unit/models/test_inbox_models.py`

**Interfaces:**
- Produces: tables and models exactly as spec 6.1, 6.3, 6.5, 6.6: `InboxItem` (all fields of 6.1; JSON for `layout`, `snapshot`;
  indexes on `created_at`, `expires_at`, `(source_app, item_ref)`), `InboxImage` (`data` BLOB, `mime`, `width_px`,
  `height_px`, `sha256`, `size_bytes`), `InboxIdempotency` (`scope_key` unique, `request_hash`, `item_id`, `outcome`,
  `job_ids`, `created_at`, **plus `settled_at` nullable and `final_state` nullable**, see Task 4), `InboxState`
  (one row, `id == 1` by check constraint, `revision` int), `Job.data_source: str | None`
  (`fresh|stored|snapshot|snapshot_fallback`, check constraint). `inbox_state` is seeded with `revision = 0`.

- [ ] **Step 1: Write failing tests.** `test_m_a_upgrades_and_downgrades_on_a_populated_db` (build 1.7.1 db, migrate to
  `20261203s1`, insert a job row, migrate to `20261213i1`: the tables exist, the old job survives with
  `data_source` null, `inbox_state` holds revision 0; downgrade to `20261203s1`: tables and column gone, job intact;
  upgrade again); `test_inbox_state_allows_one_row` (second insert fails); `test_data_source_check_constraint`;
  `test_models_match_migration` is covered by `test_alembic_consistency.py` (run it).
- [ ] **Step 2: Run** `pytest tests/integration/test_migration_20261213i1.py tests/db/test_alembic_consistency.py -q`; red.
- [ ] **Step 3: Implement** models and migration; the column drop uses `op.batch_alter_table`; the docstring states
  "no data to restore; a 1.8.x image ignores the tables".
- [ ] **Step 4: Run** the same command plus `tests/unit/models`; ruff, mypy `app/models`.
- [ ] **Step 5: Commit** `feat(inbox): inbox tables and jobs.data_source (#27)`.

### Task 3: Settings, layouts, image checks and the line writers

**Files:**
- Create: `backend/app/inbox/{__init__,layouts,images,snapshot,service}.py`, `backend/tests/unit/inbox/__init__.py`
- Modify: `backend/app/settings_store/registry.py` (`INBOX_*` keys), `backend/app/settings_store/store.py` (`_validate` for the single-key ranges; `set_many` for the cross-key rule)
- Test: `backend/tests/unit/inbox/{test_service.py,test_images.py,test_layouts.py,test_snapshot.py}`, `backend/tests/unit/settings_store/test_inbox_settings.py`

**Interfaces:**
- Produces settings (section `inbox`, no env fields): `inbox.max_items` int 500 (1..500), `inbox.expiry_days` 30 (1..365),
  `inbox.expiry_warning_days` 3 (1..30; `expiry_warning_days < expiry_days` is checked in `SettingsStore.set_many` against the effective values, the error naming only the two keys, since `_validate` sees one value), `inbox.idempotency_days` 7 (1..90), `inbox.max_image_mib` 64
  (1..1024), `inbox.freshness` enum `snapshot|fresh|fresh_with_fallback` default `fresh_with_fallback`.
- `layouts.py`: `LAYOUT_KINDS: dict[str, LayoutKind]` registering `content_type` (the value must be a `ContentType`);
  `validate_layout(layout: Mapping[str, Any]) -> dict[str, Any]` raising `LayoutKindNotSupportedError` (422
  `layout_kind_not_supported`); `CUT_VALUES = ("printer_default",)` and `validate_cut(value: str) -> str` raising
  `CutNotSupportedError` (422 `cut_not_supported`).
- `images.py`: `CheckedImage(mime, width_px, height_px, sha256, size_bytes)`;
  `check_image(data: bytes, *, max_bytes: int = 1_048_576) -> CheckedImage` raising `InboxImageError(code)`
  (`image_too_large`, `image_pixels`, `image_unsupported`, `image_corrupt`). The type comes from the bytes, the pixel
  count from the header before any decode (at most 8 000 000), then `Image.verify()`; Pillow's module-wide
  `MAX_IMAGE_PIXELS` stays untouched because other renders share it.
- `snapshot.py` (the one bounds step; every path that turns a looked-up or posted label into stored or printed data uses it):
  `to_snapshot(label: LabelData | Mapping[str, Any]) -> RawLabelData` clips to the `RawLabelData` bounds (every text and
  `qr_payload` at their caps, `secondary` at 10, `items` at 100) instead of raising;
  `snapshot_hash(snapshot: RawLabelData) -> str` (SHA-256 of the normalised JSON);
  `snapshot_to_label(snapshot: RawLabelData, *, source_app: str) -> LabelData` and `snapshot_to_sheet_data(snapshot) -> SheetRawLabelData`
  for the print paths (Tasks 9 to 11).
- `service.py` (the only writers of lines; the caller holds `write_transaction`):
  `InboxLimits.from_store(store) -> InboxLimits(max_items, expiry_days, max_image_bytes)`;
  `NewLabelLine(source_app, item_ref, layout, snapshot: RawLabelData, copies, refreshable, origin, origin_detail,
  origin_rule_id=None, intended_printer_id=None, snapshot_complete=True)`;
  `NewImageLine(source_app, origin, origin_detail, image: CheckedImage, data: bytes, medium_key: str, copies=1)`;
  `AddResult(item_id: UUID, outcome: Literal["parked","merged"], revision: int)`;
  `async add_label_line(session, line, *, limits, now=None) -> AddResult`;
  `async add_image_line(session, line, *, limits, now=None) -> AddResult`;
  `async labels_in_inbox(session) -> int` (sum of copies); `InboxFullError(labels, max)` (409 `inbox_full`). Identity per spec 6.2; a merge keeps
  `expires_at` and the snapshot, adds copies (clamped to 10) and bumps `version`; every write bumps `inbox_state.revision`
  in the same transaction; `source_app` matches `^[a-z][a-z0-9_-]{0,31}$`, validated in code.

- [ ] **Step 1: Write failing tests.** `test_label_line_is_stored_with_snapshot_hash_and_expiry`;
  `test_identical_label_merges_copies`; `test_different_date_or_code_is_a_new_line` (counter: merge on
  `(source_app, item_ref, layout)` only, goes red because the second line disappears); `test_merge_clamps_copies_at_ten`;
  `test_merge_does_not_extend_expiry`; `test_limit_counts_labels_at_the_boundary` (499 labels plus a 2-copy line gives
  `InboxFullError` and stores nothing, exactly 500 fits; counter: count lines, goes red); `test_revision_bumps_per_write`;
  `test_source_app_pattern_is_checked`; image: `test_png_and_jpeg_are_accepted`, `test_png_header_with_junk_body_is_refused`,
  `test_decode_bomb_header_is_refused_before_decoding` (a 12 000 x 12 000 PNG header, which Pillow only warns about: the
  8 MP header check refuses it and `Image.open().load` is never called), `test_pillow_bomb_error_maps_to_image_pixels`
  (a 20 000 x 20 000 header, `DecompressionBombError` caught and mapped), `test_over_one_mib_is_refused`, `test_total_image_bytes_limit` (`inbox.max_image_mib`),
  `test_image_identity_is_hash_and_medium_key`; snapshot: `test_lookup_over_the_bounds_is_clipped_not_a_500` (a
  600-character title, 12 `secondary` lines, 150 listing items: bounded result, no `ValidationError`; counter: remove
  the clipping, red with the error); settings: `test_warning_days_must_stay_below_expiry_days`; layouts: `test_unregistered_kind_is_refused`,
  `test_non_printer_default_cut_is_refused`; settings: ranges and defaults, `test_inbox_keys_have_no_env_field`.
- [ ] **Step 2: Run** `pytest tests/unit/inbox tests/unit/settings_store/test_inbox_settings.py -q`; red.
- [ ] **Step 3: Implement** as above; merge and limit checks run inside the caller's write lock.
- [ ] **Step 4: Run** same; ruff, mypy `app/inbox app/settings_store`.
- [ ] **Step 5: Commit** `feat(inbox): line writers, limits, image checks and settings (#27)`.

### Task 4: Idempotency

**Files:**
- Create: `backend/app/inbox/idempotency.py`
- Test: `backend/tests/unit/inbox/test_idempotency.py`

**Interfaces:**
- Consumes: `InboxIdempotency` (Task 2).
- Produces: `scope_key(caller: str, key: str) -> str` (`<caller>:<key>`; caller is the API key id, the key id a session
  was minted from, the SSO user, `session:<session id>` for a bootstrap session, `bypass` for the Basic bypass, the literal `webhook`, or the
  device id of the import, which the client chooses, so a collision can only hurt its own user);
  `request_hash(body: object) -> str` (SHA-256 of canonical JSON);
  `async lookup(session, scope_key, request_hash) -> IdempotencyHit | None` raising `IdempotencyConflictError(index)`
  for the same key with another body; `async remember(session, scope_key, request_hash, *, item_id, outcome, job_ids=None) -> IdempotencyHit` (inside a
  SAVEPOINT: a unique violation of `scope_key`, the race of two parallel requests, returns the existing hit instead of raising);
  `async settle(session, item_ids: Sequence[UUID], final_state: Literal["printed","removed","expired"], job_ids=None)`
  sets `settled_at` and `final_state`; `async purge(session, *, now, days)` deletes records settled more than `days` ago
  (unsettled records stay while their line exists); `class DuplicateWindow(window_s: float, clock=time.monotonic, max_entries=10_000)` with
  `recall(caller: str, body_hash: str) -> object | None` and `remember(caller, body_hash, result: object)` (in memory, one per
  process; the stored result lets a duplicate answer with the first request's `item_id` and outcome; expired entries are
  pruned on every call and the dict is bounded; 60 s for keyless adds, 10 s for Grocy).
  `settled_at`/`final_state` are the one addition to the spec's field list: retention counts from the moment the line is
  printed or removed (spec 6.5), which needs a timestamp for it.

- [ ] **Step 1: Write failing tests.** `test_same_key_same_body_returns_the_first_result`; `test_same_key_other_body_is_a_conflict_naming_only_the_index`
  (the exception text holds neither key nor body); `test_key_is_scoped_per_caller` (two callers, same key, no clash);
  `test_key_after_print_adds_nothing` (settled record still found for `idempotency_days`; counter: delete the record in
  `settle`, the retry parks again, red); `test_purge_keeps_unsettled_and_recent_settled`; `test_window_expires_after_its_seconds`
  (fake clock); `test_window_is_per_caller_and_body`; `test_window_returns_the_first_result_and_is_bounded`;
  `test_remember_after_a_unique_violation_returns_the_existing_hit` (counter: let the violation propagate, red).
- [ ] **Step 2: Run** `pytest tests/unit/inbox/test_idempotency.py -q`; red.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** same; ruff, mypy `app/inbox`.
- [ ] **Step 5: Commit** `feat(inbox): idempotency records and duplicate window (#27)`.

### Task 5: The `inbox` event channel

**Files:**
- Create: `backend/app/inbox/events.py`
- Modify: `backend/app/api/routes/events_v1.py` (subscribe every read caller, snapshot item), `backend/app/services/sse_snapshot.py` or the snapshot assembly it feeds
- Test: `backend/tests/unit/inbox/test_events.py`, `backend/tests/integration/api/test_events_v1.py`

**Interfaces:**
- Produces: `INBOX_CHANNEL = "inbox"`, `INBOX_CHANGED = "inbox.changed"`, `INBOX_EXPIRING = "inbox.expiring"`;
  `publish_changed(bus: EventBus | None, *, revision: int, reason: Literal["added","updated","removed","printed","expired","accepted"], item_ids: Sequence[UUID], lines: int, labels: int, waiting: int) -> None`
  (data keys exactly `revision, reason, item_ids, lines, labels, waiting`; swallows and logs a failing subscriber like
  `sheets/events.publish_touched`); `publish_expiring(bus, *, lines, labels, earliest_expires_at)`;
  `async inbox_summary(session) -> InboxSummary(lines, labels, waiting, expiring_soon_lines, expiring_soon_labels, revision)`
  (`waiting` counts labels of lines with `origin != "ui"`), reused by `GET /inbox` (Task 6) and the stream snapshot.

- [ ] **Step 1: Write failing tests.** `test_changed_event_has_exactly_the_documented_keys_and_no_text` (assert the key
  set; counter: add `title` to the payload, red); `test_publish_survives_a_failing_subscriber`; `test_summary_counts_labels_not_lines_and_waiting_by_origin`;
  integration: `test_read_stream_gets_inbox_events_and_a_snapshot_frame_on_connect` (a reconnect resyncs counts);
  `test_inbox_events_need_no_printer_restriction` (a key restricted to one printer still sees the channel).
- [ ] **Step 2: Run** `pytest tests/unit/inbox/test_events.py tests/integration/api/test_events_v1.py -q`; red.
- [ ] **Step 3: Implement**; the stream subscribes to `inbox` for every authenticated read caller as it does for `sheets`.
- [ ] **Step 4: Run** same; ruff, mypy.
- [ ] **Step 5: Commit** `feat(inbox): inbox event channel (#27)`.

### Task 6: Inbox API, reading and adding

**Files:**
- Create: `backend/app/api/routes/inbox.py`, `backend/app/schemas/inbox.py`, `backend/app/inbox/lookup.py`, `backend/app/api/inbox_body.py`
- Modify: `backend/app/main.py` (register the router), `backend/app/api/error_handlers.py` (new error codes join the envelope), `frontend/src/api/schema.gen.ts`
- Test: `backend/tests/integration/api/test_inbox_read.py`, `test_inbox_add.py`, `backend/tests/unit/api/test_route_auth_coverage_guardrail.py` (new routes are covered)

**Interfaces:**
- Consumes: `add_label_line`, `add_image_line`, `InboxLimits` (Task 3), `scope_key`, `lookup`, `remember`, `DuplicateWindow` (Task 4), `publish_changed`, `inbox_summary` (Task 5), `require_inbox`/`require_read` (Task 1).
- Produces: `GET /api/v1/inbox` (`read`) answering `InboxRead` exactly as spec 8.1 (items oldest first, `revision`, `limits`,
  `freshness`, `summary`; per label line `snapshot` holds `title` and `primary_id` only, never `qr_payload`, ADR 0033;
  `expires_in_days`, `title`); `GET /api/v1/inbox/items/{id}/image` (`read`, bytes with stored `Content-Type`,
  `Content-Disposition: inline`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox`);
  `POST /api/v1/inbox/items` (scope `inbox`) with `InboxAddRequest{items: list[InboxItemIn] (1..50)}`,
  `InboxItemIn{layout, copies=1, lookup?: {app, identifier}, data?: RawLabelData, idempotency_key?: str(1..128 printable ASCII)}`
  (no `image`, spec 6.3), answer `{revision, results:[{index, outcome, item_id, duplicate}]}` with no snapshot field;
  an `Idempotency-Key` header equals the key of a single-item request.
  `inbox/lookup.py`: `async lookup_snapshot(lookup: AppLookupService, app: str, identifier: str, deadline: BatchDeadline) -> LabelData`
  (gate from `services/lookup_gate`, then `printed_label(...)` like `PrintService._resolve_label_data`, so a snapshot
  prints what a fresh print would). `api/inbox_body.py`: `capped_json(model, limit=262_144)` dependency reading through
  `read_bounded` and turning a pydantic failure into `RequestValidationError` (envelope with field paths only).
  Errors: `409 inbox_full`, `409 idempotency_conflict` (index only), `422 invalid_request`, `422 integration_unknown_app`,
  `422 layout_kind_not_supported`, `404 app-lookup-not-found` (`item_index`), `503 integration_unavailable`
  (`Retry-After: 30`, nothing stored), `503 integration_not_configured`, `429`. Lookups are charged with
  `charge_lookup_fan_out(auth, n)`. A source that is down with display `data` present parks the line from it with
  `snapshot_complete=false`, `refreshable=true`; reference only refuses the whole request.

- [ ] **Step 1: Write failing tests.** Read: `test_get_inbox_lists_lines_with_counts`, `test_get_snapshot_has_no_qr_payload`,
  `test_image_route_sets_nosniff_and_sandbox_headers`, `test_get_needs_read_scope` (an `inbox` key: 403).
  Add: `test_lookup_add_stores_the_looked_up_snapshot` (plugin mock called once, `refreshable` true);
  `test_data_only_add_is_manual`; `test_same_key_twice_is_one_line` (second answer `duplicate: true`, same `item_id`);
  `test_two_parallel_requests_with_the_same_key_make_one_line` (`asyncio.gather`, both 200, exactly one `duplicate: true`;
  counter: drop the in-transaction re-check and the violation surfaces as a 500, red);
  `test_same_key_other_body_is_409_naming_only_the_index`; `test_keyless_repeat_within_60s_is_a_duplicate` (answers the first `item_id`);
  `test_source_down_with_display_data_parks_incomplete`; `test_source_down_reference_only_is_503_and_stores_nothing`
  (all or nothing across a 2-item request); `test_inbox_full_is_409_and_stores_nothing`; `test_unknown_app_is_422`;
  `test_answer_never_contains_the_snapshot` (assert on the raw JSON text); `test_inbox_key_can_add_but_not_read`;
  `test_hostile_text_is_stored_bounded_and_listed_as_text` (markup, NUL, U+202E, 500-character and emoji titles: no 5xx,
  bounds hold, returned unchanged and unescaped as data); `test_error_bodies_do_not_echo_body_or_key`; `test_lookup_over_the_bounds_is_clipped_not_a_500` (an over-long name and
  more than 10 lines from the plugin mock, snapshot built by `to_snapshot`);
  `test_body_over_256_kib_is_413`; upstream error (plugin raises `LookupFailedError`) and network error (`httpx.ConnectError`)
  each map to the documented status with the fixed message.
  Counter-tests: inject a failure between "line stored" and "idempotency record stored" and assert one transaction, so
  nothing partial survives (counter: commit the line first, the line survives without its record, red); drop the `snapshot_complete` flag on fallback and the incomplete test goes red.
- [ ] **Step 2: Run** `pytest tests/integration/api/test_inbox_read.py tests/integration/api/test_inbox_add.py tests/unit/api/test_route_auth_coverage_guardrail.py -q`; red.
- [ ] **Step 3: Implement** the routes and schemas; order per request: check idempotency first (a cheap short-circuit with no upstream call), then the lookups, then one
  `write_transaction` that re-checks, inserts the lines and records the keys atomically, a unique violation returning the
  existing line as a duplicate; publish after commit. One `InboxItemRead` serializer in `schemas/inbox.py` (title and
  `primary_id` of the snapshot, never `qr_payload`, ADR 0033) serves GET, the 409 details, the PATCH answer and the import
  answer; no route returns the model raw.
- [ ] **Step 4: Run** same; ruff, mypy; `pnpm gen:api`.
- [ ] **Step 5: Commit** `feat(inbox): read and add API (#27)`.

### Task 7: Inbox API, changing and removing

**Files:**
- Modify: `backend/app/api/routes/inbox.py`, `backend/app/schemas/inbox.py`, `backend/app/inbox/service.py` (`update_item`, `delete_lines`, `remove_lines`, `clear`)
- Test: `backend/tests/integration/api/test_inbox_change.py`

**Interfaces:**
- Consumes: Task 6 module, `settle` (Task 4).
- Produces (scope `print`): `PATCH /inbox/items/{id}` body `{version, copies?, layout?}` (at least one; `layout` is the tagged format, validated by
  `validate_layout`, bumps `version`, and is how the per-line Layout select edits a line; the spec's PATCH only had `copies`); `DELETE /inbox/items/{id}?version=`;
  `POST /inbox/remove` body `{items:[{id, version}]}`; `DELETE /inbox` body `{revision}`. Stale version: `409 inbox_item_changed`
  with the current line in `error_detail` (the `InboxItemRead` form, never raw); unknown line `404 inbox_item_not_found`; a wrong `revision` on clear
  `409 inbox_changed`. Each removal calls `settle(..., "removed")` and publishes `inbox.changed`.
  `service.update_item(session, item_id, version, *, copies=None, layout=None) -> InboxItem`,
  `delete_lines(session, ids) -> None` (deletes the lines **and their `inbox_images` rows** in the same transaction; every
  removal path uses it: this task, `finish_print`, expiry), `remove_lines(session, refs) -> list[UUID]`,
  `clear(session, revision) -> list[UUID]`.

- [ ] **Step 1: Write failing tests.** `test_patch_copies_bumps_version`; `test_patch_with_stale_version_is_409_and_returns_the_line`;
  `test_delete_unknown_line_is_404`; `test_remove_is_all_or_nothing` (one stale ref leaves the others);
  `test_clear_needs_current_revision`; `test_read_key_cannot_change_or_remove` (403) and `test_read_key_can_still_add`;
  `test_removed_line_is_settled_for_idempotency`; `test_copies_out_of_range_is_422`; `test_patch_layout_bumps_version_and_rejects_an_unregistered_kind`;
  `test_conflict_detail_has_no_qr_payload` (a `print` key triggers it; assert on the raw JSON; counter:
  serialise the model raw, the key appears, red); `test_removing_an_image_line_removes_its_bytes`.
  Counter: skip the version check in `update_item` and `test_patch_with_stale_version...` goes red.
- [ ] **Step 2 to 5:** run `pytest tests/integration/api/test_inbox_change.py -q` (red), implement, run green with ruff, mypy, `pnpm gen:api`; commit `feat(inbox): change and remove API (#27)`.

### Task 8: Import from `localStorage`

**Files:**
- Modify: `backend/app/api/routes/inbox.py`, `backend/app/schemas/inbox.py`
- Test: `backend/tests/integration/api/test_inbox_import.py`

**Interfaces:**
- Produces: `POST /api/v1/inbox/import` (`read`) body `{device_id: str(8..64), lines:[{app, id, name, content_type, copies}]}` (at most 500);
  key per line `<device_id>:<app>:<id>` through `scope_key(device_id, ...)`; looks each line up for a snapshot, on lookup
  failure stores a name-only snapshot with `snapshot_complete=false` (B31); `origin="ui"`; merge by the identity rule;
  answer `{revision, results:[{index, outcome, item_id, duplicate, snapshot_complete}]}`. An `inbox`-only key is refused
  (403) so the softer rule is not open to other apps. The device id is client-chosen; a collision can only merge a
  caller's own imports. Snapshots are built by `to_snapshot`; the answer uses `InboxItemRead`.

- [ ] **Step 1: Write failing tests.** `test_import_looks_up_and_merges_by_identity`; `test_failed_lookup_imports_a_name_only_line`
  (upstream error and network error variants); `test_two_imports_of_the_same_device_import_once` (two tabs, retry after a
  lost response; counter: key by app and id only, a second device's import merges into the first, red);
  `test_inbox_key_cannot_import`; `test_more_than_500_lines_is_422`; `test_unknown_content_type_is_dropped_to_the_apps_default`
  (the old `spoolLineContentType` rule, same values as `frontend/src/features/lookup/apps.ts`).
- [ ] **Step 2 to 5:** red run, implement, green run with lint and `pnpm gen:api`; commit `feat(inbox): import from localStorage (#27)`.

### Task 9: Freshness resolution and claims

**Files:**
- Create: `backend/app/inbox/resolve.py`, `backend/app/inbox/claims.py`
- Test: `backend/tests/unit/inbox/test_resolve.py`, `backend/tests/integration/test_inbox_claims.py`

**Interfaces:**
- Consumes: `lookup_snapshot` (Task 6), `InboxItem`, `write_transaction` (`repositories/write_lock.py:83`), `settle`.
- Produces: `DataSource = Literal["fresh","stored","snapshot","snapshot_fallback"]`;
  `LineRef(id: UUID, version: int)`; `ClaimedLine` (frozen copy of the line's fields: id, version, kind, source_app,
  item_ref, layout, copies, snapshot, refreshable, snapshot_complete, image_id, medium_key);
  `ResolvedLine(line: ClaimedLine, label: LabelData, data_source: DataSource)`;
  `async resolve_line(line, *, freshness: str, lookup, deadline, cache: LinePreviewCache | None = None) -> ResolvedLine`
  (rules of spec 10.1: non-refreshable lines are `stored` under every setting and never looked up; `snapshot` makes no
  call; `fresh` raises the integration's error; `fresh_with_fallback` falls back on `LookupFailedError`,
  `IntegrationNotConfiguredError`, `AppLookupNotFoundError`, `LookupDeadlineError`; a lookup never overwrites the snapshot; lookups become data through `to_snapshot` / `snapshot_to_label`, so an
  over-long upstream value is clipped, never a 500);
  `LinePreviewCache(ttl_s=60, clock=...)` keyed `(app, ref)`, failures cached too;
  `CLAIM_TTL = timedelta(minutes=5)`;
  `async claim_lines(session, refs: Sequence[LineRef], *, now=None) -> tuple[UUID, list[ClaimedLine]]` (inside one
  `write_transaction`: stale version raises `InboxItemChangedError(current)` 409, a live claim of another claim id
  `InboxItemPrintingError` 409, missing `InboxItemNotFoundError` 404; sets `claim_id` and `claimed_until` and bumps `version` (spec 6.1; the returned lines carry the post-claim
  version); no lookup, no render, no network inside);
  `async release_claim(session, claim_id)` (clears the claim and bumps `version`);
  `async finish_print(session, claim_id, printed: Sequence[PrintedLine(item_id, copies)], *, job_ids) -> FinishResult(kept_changed: list[UUID])`
  (second short transaction guarded by version and claim: fully printed lines are removed through `service.delete_lines` (their image rows too) and settled `printed`, a
  partly printed line gets `copies` reduced and `version` bumped, a line changed meanwhile stays and is listed).

- [ ] **Step 1: Write failing tests.** Resolve: `test_snapshot_mode_makes_zero_client_calls` (assert call count 0);
  `test_fresh_mode_refuses_on_failure_with_the_integration_error`; `test_fallback_prints_the_snapshot_after_a_call_was_made_and_flags_it`;
  `test_lines_without_a_source_report_stored_under_every_setting`; `test_lookup_does_not_overwrite_the_snapshot`;
  `test_incomplete_snapshot_prints_name_only`; `test_preview_cache_holds_failures_for_60_seconds` (fake clock; the print
  path passes no cache and looks up again). Claims: `test_claim_takes_lines_and_sets_expiry`; `test_claim_and_release_bump_the_version`; `test_over_long_upstream_value_is_clipped_on_resolve`;
  `test_second_claim_of_the_same_lines_is_refused` (counter: do not write `claim_id`, the second claim succeeds, red);
  `test_expired_claim_can_be_taken_over`; `test_stale_version_is_409_and_nothing_is_claimed`; `test_claim_runs_no_network_call`
  (patch the lookup to raise, claim still succeeds); `test_release_on_every_exit_path`;
  `test_finish_removes_printed_reduces_partial_keeps_changed` (copies edited meanwhile lands in `kept_changed`);
  `test_finish_after_claim_expiry_does_not_remove_a_line_another_claim_holds`.
- [ ] **Step 2 to 5:** run `pytest tests/unit/inbox/test_resolve.py tests/integration/test_inbox_claims.py -q` (red), implement, green, ruff, mypy; commit `feat(inbox): freshness resolution and claims (#27)`.

### Task 10: Tape print from the inbox

**Files:**
- Create: `backend/app/api/routes/inbox_print.py`, `backend/app/api/batch_target.py` (the printer resolution, access check, backend router and service lookup that `routes/batch.py` does between its ACL check and `dispatch_batch`, extracted as `resolve_tape_target(...)` and used by both routes: move only, the batch tests stay unchanged; copying about 120 lines is not allowed)
- Modify: `backend/app/services/batch_dispatch.py` (`item_meta` keyword), `backend/app/services/print_service.py` (`submit_batch_job(..., item_meta=...)`, payload and `Job.data_source`), `backend/app/schemas/job.py` and `backend/app/api/job_views.py` (`printed_from_snapshot`, `data_source`), `backend/app/main.py`
- Test: `backend/tests/integration/api/test_inbox_print_tape.py`, `backend/tests/unit/test_batch_dispatch.py`, `backend/tests/unit/api/test_job_answers_go_through_job_views.py`, `backend/tests/unit/test_payloads_readable_by_1_7_1.py` (ADR 0034 guard: a case for `payload.item_ref` and `data_source`)

**Interfaces:**
- Consumes: `claim_lines`, `resolve_line`, `finish_print`, `release_claim` (Task 9); `dispatch_batch`; `resolve_half_cut` and the batch route's printer resolution (`routes/batch.py`).
- Produces: `POST /api/v1/inbox/print/{printer_key}` (`print`) body `{items:[LineRef] (1..500), half_cut_override?: bool}`;
  `BatchItemMeta(source_app: str, item_ref: str | None, data_source: DataSource)` and
  `dispatch_batch(..., item_meta: Sequence[BatchItemMeta] | None = None)` passed to
  `PrintService.submit_batch_job(..., item_meta=None)` (internal keyword; the public `/batch` schema and `schema.gen.ts`
  for it do not change, B42). When given, the job payload's `label_data.source_app` and a new `payload.item_ref` carry
  the line's values and `Job.data_source` is set (a spool-label batch uses the same path). Answer: the batch response
  plus `data_sources: [{item_id, data_source}]` and `kept_changed`. `JobRead` gains `data_source: str | None` and
  `printed_from_snapshot: bool` (true for `snapshot`, `snapshot_fallback`). Extra errors: `409 inbox_item_changed`,
  `409 inbox_item_printing`, `409 media_kind_mismatch` (page printer), lookups made under `fresh` modes are charged with `charge_lookup_fan_out(auth, n)` before they start, `422 selection_too_large`
  (`error_detail {labels, max}`), `422 image_lines_not_printable` (until P5).

- [ ] **Step 1: Write failing tests.** `test_print_sends_one_batch_and_removes_printed_lines`; `test_stale_version_is_409_and_nothing_is_queued`;
  `test_claimed_lines_are_409_inbox_item_printing`; `test_job_payload_keeps_source_app_and_item_ref_not_manual`
  (counter: drop `item_meta` in `submit_batch_job`, `source_app` reads `manual`, red); `test_data_source_is_on_the_job_and_flags_printed_from_snapshot`;
  `test_fresh_with_fallback_prints_snapshot_and_flags_it`; `test_snapshot_mode_calls_no_integration`;
  `test_lines_without_a_source_report_stored_and_no_warning`; `test_selection_over_500_labels_counts_copies` (`selection_too_large`);
  `test_image_line_is_422_until_p5`; `test_page_printer_is_409_media_kind_mismatch`; `test_printer_not_allowed_is_403`;
  `test_queue_refusal_releases_the_claim_and_keeps_the_lines` (printer offline, the queued-run cap; upstream-error
  variant); `test_lookup_network_error_under_fresh_keeps_lines`; `test_crash_after_the_queue_accepted_keeps_the_printed_line_and_never_loses_an_unprinted_one`
  (patch `finish_print` to raise; counter: remove lines before queueing, an unprinted line is lost, red);
  `test_half_cut_override_follows_resolve_half_cut`; `test_public_batch_schema_is_unchanged`;
  `test_item_ref_and_data_source_payload_keys_are_readable_by_1_7_1`; `test_resolved_label_is_clipped_into_the_print_request`
  (`snapshot_to_label` then `PrintRequest.data`, an over-long name, no 500). The inbox resolves lookups before
  `dispatch_batch` claims its queue slot, so a refused queue wastes those lookups; accepted and noted, not fixed.
- [ ] **Step 2 to 5:** run the three files (red), implement, green with ruff, mypy `app/services app/api`, `pnpm gen:api`; commit `feat(inbox): tape print from the inbox (#27)`.

### Task 10a: Line preview and print check (the cart's per-line previews and flags)

**Files:**
- Create: `backend/app/api/routes/inbox_preview.py`; Modify: `backend/app/main.py`, `frontend/src/api/schema.gen.ts`
- Test: `backend/tests/integration/api/test_inbox_preview.py`

**Interfaces:**
- Consumes: `snapshot_to_label` (Task 3), `services/render_check.py` (`check_items`, verify that it accepts raw data or add a thin
  raw-data entry), the render path of `POST /api/v1/render/preview` (including how it treats callers that may not print),
  `usable_printer`. Replaces the browser-side `useCartCheck` (`/render/check` took `lookup` items; webhook, manual and
  incomplete lines have none).
- Produces (scope `read`, writes nothing, makes **no lookup**, works on the stored snapshot):
  `POST /api/v1/inbox/preview` body `{item_id, printer_key, layout?, sheet_type?}` answering a PNG of the line for the
  printer's tape (tape printer) or as one cell of `sheet_type` (page printer); `layout` previews a layout that is not saved yet;
  `POST /api/v1/inbox/check` body `{printer_key, items:[LineRef]}` answering `{results:[{item_id, ok, error_code?, error_detail?}]}`
  with the checks of `check_items` run on the stored snapshots (QR too long for the tape, content type data mismatch,
  unsupported tape, render failed). No response and no error detail contains `qr_payload`; for a caller that may not print the
  picture carries the stand-in code, as the sheet preview does for `viewer`.

- [ ] **Step 1: Write failing tests.** `test_preview_uses_the_stored_snapshot_and_makes_no_lookup` (plugin mock call count 0);
  `test_preview_of_a_webhook_line_without_lookup_works`; `test_preview_of_an_unsaved_layout`; `test_check_flags_a_qr_too_long_for_the_tape`;
  `test_check_reports_content_type_data_mismatch`; `test_responses_never_contain_qr_payload` (read key, raw JSON; counter:
  return the snapshot's `qr_payload` in `error_detail`, red); `test_read_key_gets_the_stand_in_code`; `test_inbox_key_is_403`;
  `test_unknown_line_is_404`; `test_tape_and_page_printers_both_work`; upstream-free path means no network error case, but a
  render failure maps to the documented code.
- [ ] **Step 2 to 5:** run the file (red), implement, green with ruff, mypy `app/api`, `pnpm gen:api`; commit `feat(inbox): line preview and print check (#27)`.

### Task 11: Sheet preview and print from the inbox

**Files:**
- Create: `backend/app/api/routes/inbox_sheet.py`, `backend/app/inbox/sheet_plan.py`
- Modify: `backend/app/schemas/sheet_print.py` (subclasses only, no change to existing models), `backend/app/sheets/print_service.py` and `backend/app/sheets/reservation.py` (`ItemMeta` gains `data_source`; the page payload builders `_cell_payload`/`_page_payload` carry it per cell and the worst value on the job), `backend/app/main.py`
- Test: `backend/tests/integration/api/test_inbox_print_sheet.py`, `backend/tests/unit/inbox/test_sheet_plan.py`, `backend/tests/unit/test_payloads_readable_by_1_7_1.py` (a case for the cell `data_source`, ADR 0034)

**Interfaces:**
- Consumes: Task 9; `print_service.preview`, `print_service.print_sheets` (`sheets/print_service.py:1199,1932`), `PlacementInModel`, `SheetItem`, `SheetPrintRequest`, `ExpectedPageModel`, `usable_printer` (`routes/sheet_common.py:42`), `preview_slot`.
- Produces: `POST /api/v1/inbox/sheet/preview/{printer_key}` (`read`) and `POST /api/v1/inbox/sheet/print/{printer_key}` (`print`)
  with `InboxSheetRequest{items:[LineRef], placements, tray, expected_cells}`; `InboxSheetPreview(SheetPreview)` adds
  `item_map: [{index, inbox_item_id, copy, source_app, title}]`, `next_sheet: [{inbox_item_id, copies_placed, copies_total}]`,
  `not_printable: [{inbox_item_id, reason}]` (`content_type_not_supported`, `unavailable`, `image_size_mismatch`,
  `image_print_not_available`), `data_sources`; `sheet_plan.expand_lines(resolved) -> list[SheetItem]` (one item per
  copy, in the order sent, raw `data` from the resolved label, `source=source_app`, `ref=item_ref`, `purpose=title`).
  Overflow is already handled by the existing route: the response's `placed` and `remaining` name how many of the
  expanded items the first sheet took, so `next_sheet` is the expanded tail from index `placed` grouped by line (a line
  may be split: "n of m copies"); no second placement is ever added. An item the sheet type cannot show raises
  `ItemContentMismatchError`/`cell_label_too_large` with `item_index`; the route moves that line to `not_printable`
  and plans again (bounded by the number of lines; the checks run before drawing, so a retry is cheap). Print: after the
  queue accepted, `finish_print` removes fully placed lines, reduces a partly placed line to its remainder with a bumped
  `version` (B40) and leaves `next_sheet` and `not_printable` lines; a `502 print_interrupted` counts only the pages
  named in `error_detail.job_ids` as printed. Claims, versions, `409 plan_changed` and `409 insufficient_cells` behave as
  in Tasks 9 and 10. Under `fresh` a failing lookup marks the line `not_printable` (`unavailable`) in the preview and
  refuses the print; page jobs store the worst `data_source` of their cells in `jobs.data_source` and the per-cell value in
  their payload; `data_source` travels per item through the extended `ItemMeta` (`SheetItem` itself gains no field), and the
  lookups of a `fresh` mode are charged with `charge_lookup_fan_out(auth, n)` as in Task 10. The expanded items use
  `snapshot_to_sheet_data` (clipped, never a 500).

- [ ] **Step 1: Write failing tests.** Plan: `test_expand_makes_one_item_per_copy_in_order`; `test_split_line_reports_n_of_m_copies`.
  Routes: `test_preview_maps_cells_to_lines_and_writes_nothing` (no sheet, reservation or inbox change);
  `test_preview_puts_the_overflow_in_next_sheet_without_a_second_placement`; `test_unsupported_content_type_is_not_printable_and_the_rest_is_placed`;
  `test_print_removes_placed_lines_and_keeps_next_sheet_and_not_printable`; `test_partly_placed_line_keeps_its_remainder_as_copies_with_a_bumped_version`
  (counter: remove the line, the remainder is lost, red); `test_two_prints_of_the_same_lines_print_once`
  (second answers `409 inbox_item_printing`; counter: no claim, both print, red); `test_plan_changed_is_409_and_nothing_printed`;
  `test_stale_version_is_409`; `test_job_payload_cells_keep_source_and_ref`; `test_fresh_mode_marks_unavailable_lines_not_printable`;
  `test_read_key_can_preview_but_not_print`; `test_cell_data_source_payload_key_is_readable_by_1_7_1`; `test_fresh_mode_lookups_are_charged_to_the_key`; `test_printer_must_be_a_page_printer` (409 `media_kind_mismatch`);
  `test_partial_print_removes_only_queued_copies`; upstream error and network error on the lookup path.
- [ ] **Step 2 to 5:** run both files (red), implement, green with ruff, mypy `app/inbox app/api`, `pnpm gen:api`; commit `feat(inbox): sheet preview and print from the inbox (#27)`.

### Task 12: Rule tables (M-b), sources and the engine

**Files:**
- Create: `backend/app/models/rules.py`, `backend/alembic/versions/2026_12_13_0002-20261213i2_print_rules.py`, `backend/app/inbox/sources.py`, `backend/app/inbox/rules.py`
- Modify: `backend/app/models/__init__.py`
- Test: `backend/tests/unit/inbox/test_rules_engine.py`, `backend/tests/unit/inbox/test_sources.py`, `backend/tests/integration/test_migration_20261213i2.py`

**Interfaces:**
- Produces: tables `integration_print_defaults(integration PK, decision JSON, version, updated_at)` and
  `print_rules(id UUID, integration, position, name, enabled, conditions JSON, outcome JSON, source, version, created_at, updated_at)`
  with a unique `(integration, position)`; M-b upgrade/downgrade.
  `PropertyDef(name, type: Literal["enum","text","number","bool"], label, choices=())`;
  `RuleSource(key, display_name, properties, content_types, extract_properties: Callable[[Any], dict[str, Any]], presets=())`;
  `RULE_SOURCES: dict[str, RuleSource]` with `grocy` registered (`label_type` enum, `name` text, `entity_id` number;
  content types `GROCY_LABEL_CONTENT_TYPES`; `extract_properties(document)` takes `label_type` from the code as
  `_target_type` does, `product` when unreadable, `name` from the field of that type, `entity_id` from the code's second part);
  `Condition(property, op, value)`; `Decision(target, printer, sheet_type, layout, cut="printer_default", copies=1)`;
  `Outcome = SkipOutcome | PrintOutcome(decisions: 1..4)`; `RuleSet(integration, version, default: Decision, rules: list[Rule], preset: bool)`;
  `async load_rule_set(session, integration) -> RuleSet` (no row means the preset default: `target inbox`, no printer,
  the source's first content type, one copy); `evaluate(rule_set, properties) -> Outcome` (pure: enabled rules by `position`,
  first match wins, all conditions AND, none matches gives the default as a `print` outcome, a missing property makes every
  operator false including `is_not`/`is_none_of`; text compares NFC and case-insensitively; no regular expressions;
  at most 8 conditions, 50 values, 120 characters); `resolve(outcome, default) -> list[ResolvedDecision]` (a null field
  inherits as a unit: a decision naming a printer keeps its own `sheet_type`, a null printer takes the default's printer
  and sheet type together; `layout` null takes the default's; the slug of a final null printer stays `None`: "first enabled
  tape printer" is looked up at execution); `unreachable_rules(rules) -> set[UUID]`.
  Spec names `evaluate(integration, properties)`; the plan splits the loading from the pure function so the tester and the
  receiver share one pure path.

- [ ] **Step 1: Write failing tests.** Engine: `test_first_match_wins_and_order_changes_the_result`; `test_all_conditions_must_hold`;
  `test_missing_property_never_matches` (every operator, `is_not` included; counter: treat missing as empty text, `is_not`
  matches, red); `test_operators_by_type` (table-driven: enum, text NFC and case, number, bool, bad operator for the type
  is refused); `test_no_match_applies_the_default`; `test_skip_outcome`; `test_two_decisions_make_two_resolved_decisions`;
  `test_decision_with_a_printer_does_not_take_the_defaults_sheet_type` (counter: mix them, red);
  `test_null_printer_takes_printer_and_sheet_type_as_a_unit`; `test_unreachable_rule_after_a_catch_all`;
  `test_limits_8_conditions_50_values_120_chars`; `test_five_decisions_are_refused`; `test_no_row_means_the_parking_preset`.
  Sources: `test_grocy_extracts_type_name_entity_id`, `test_grocy_unreadable_code_is_product_and_missing_name_is_unset`,
  `test_source_properties_and_layouts_are_declared`. Migration: M-b up and down on a populated database.
- [ ] **Step 2 to 5:** run the three files (red), implement, green with ruff, mypy `app/inbox`; commit `feat(rules): rule tables, grocy source and engine (#27)`.

### Task 13: Rules API and tester

**Files:**
- Create: `backend/app/api/routes/print_rules.py`, `backend/app/schemas/print_rules.py`
- Modify: `backend/app/main.py`, `backend/app/api/error_handlers.py`
- Test: `backend/tests/integration/api/test_print_rules_api.py`, `backend/tests/integration/api/test_print_rules_tester.py`

**Interfaces:**
- Consumes: Task 12 and `printers_repo.get_by_slug`, `types_repo.get_by_key`.
- Produces (scope `admin`, spec 7.6): `GET /print-rules`, `PUT /print-rules/{integration}/default`,
  `POST /print-rules/{integration}/rules`, `PATCH .../rules/{id}`, `DELETE .../rules/{id}?version=`,
  `PUT .../order`, `POST /print-rules/test`. Every write carries the integration's `version` (the default row's, created
  on first write) and answers `409 rules_changed` with the current version when stale. Validation refuses: unknown
  integration, property or operator for the property type, a wrong value type, an unknown printer slug or sheet type
  (archived types are refused for new writes and only warned about when stored), `print_now` on a page printer with no
  resolvable sheet type, `cut` other than `printer_default` (`422 cut_not_supported`), an unregistered layout kind
  (`422 layout_kind_not_supported`), more than 100 rules; `order` must name every rule once. The tester takes
  `{integration, properties}` or `{integration, payload}` (run through the source's `extract_properties`), writes nothing,
  and answers properties, each rule in order with matched or the first failing condition, the winner or `default`, the
  resolved decisions in words, and warnings (printer disabled or missing, page printer without a valid sheet type, unknown
  layout, unreachable rules).

- [ ] **Step 1: Write failing tests.** CRUD happy, error and stale paths for each route; `test_stale_version_is_409_with_current_version`
  (counter: skip the check, the second writer overwrites, red); `test_order_must_name_every_rule_once`;
  `test_default_must_not_be_skip` and `test_default_needs_target_and_layout_resolvable`; `test_validation_errors_name_field_paths_only`;
  `test_read_and_print_keys_are_403`; `test_get_returns_the_whole_page_in_one_answer` (integrations, properties, layouts,
  default or `preset: true`, rules, registered layout kinds); tester: `test_tester_uses_the_receivers_extract_properties`
  (counter: a tester with its own extraction diverges on a payload with a missing name, red); `test_tester_writes_nothing`
  (row counts before and after, no job, no inbox line); `test_tester_warns_on_disabled_printer_and_missing_sheet_type`;
  `test_tester_shows_the_first_failing_condition`; `test_tester_skip_result`.
- [ ] **Step 2 to 5:** run both files (red), implement, green with ruff, mypy, `pnpm gen:api`; commit `feat(rules): rules API and tester (#27)`.

### Task 14: Grocy label settings become a default plus rules

**Files:**
- Create: `backend/app/inbox/legacy_grocy.py`
- Modify: `backend/app/sheets/type_service.py` (`_sheet_type_setting_keys`, `types_in_settings` :659-695, used by `delete_type` and the archive and delete routes of `routes/sheet_types.py`)
- Modify: `backend/alembic/versions/2026_12_13_0002-20261213i2_print_rules.py` (data step), `backend/app/settings_store/registry.py` (`SettingDef.deprecated: bool = False`), `backend/app/settings_store/store.py` (`describe` skips deprecated keys; stored values still load)
- Test: `backend/tests/integration/test_migration_20261213i2.py` (extend), `backend/tests/unit/inbox/test_legacy_grocy.py`, `backend/tests/unit/settings_store/test_store.py`, `backend/tests/integration/api/test_sheet_type_guard_rules.py`

**Interfaces:**
- Produces: `legacy_grocy.plan(read: Callable[[str], Any]) -> LegacyPlan(default: Decision, rules: list[tuple[str, Decision]]) | None`
  (`None` unless `integrations.grocy.label.enabled` is stored `true` or any other `integrations.grocy.label.*` key is stored,
  B32). Default: `print_now`, the default printer and sheet type, layout `qr_two_lines`, one copy. Then per label type in
  `GROCY_LABEL_TYPES` order: today's effective target (own printer with its own sheet type, else the default's printer and
  sheet type; the type's content type); if it differs from the default a rule `label_type is <type>` with `source = migration`
  whose decision carries the type's own printer and sheet type (null when it inherits) and its content type. The migration
  calls `plan` with a raw `app_settings` reader; tests use `seed_rules_from_legacy_settings(session, store)` for the same
  result. `types_in_settings` also reads the `sheet_type` of `integration_print_defaults` and of every `print_rules` decision (the
  new source of truth; the deprecated keys alone would leave the guard blind), so a sheet type used by any rule or default
  cannot be deleted or archived. `resolve_grocy_target` and `resolve_grocy_sheet_type` stay in `routes/grocy_label.py` with
  the comment `# legacy oracle: the golden test only`, imported by tests, not by production code. The old keys other than `integrations.grocy.label.enabled` get `deprecated=True`: registered, ignored by the route,
  hidden from `describe()`. The downgrade drops the tables; the data step's downgrade is a documented no-op.

- [ ] **Step 1: Write failing tests.** `test_golden_table_same_printer_sheet_type_and_content_type_per_label_type` (for
  six stored configurations and all five types, `resolve(evaluate(...))` equals `resolve_grocy_target` /
  `resolve_grocy_sheet_type` and the stored content type; the old functions stay in `routes/grocy_label.py` as the oracle);
  `test_stock_entry_gets_a_rule_even_when_nothing_was_configured_because_its_default_layout_differs`;
  `test_types_that_behave_like_the_default_get_no_rule`; `test_never_configured_installation_gets_no_rows_and_the_parking_preset`;
  `test_disabled_with_a_stored_key_still_migrates`; `test_upgrade_then_downgrade_leaves_the_old_keys_intact`;
  `test_deprecated_keys_are_hidden_but_a_stored_value_never_becomes_an_unknown_key`;
  `test_type_used_only_by_a_rule_cannot_be_deleted_or_archived` and `test_type_used_by_an_integration_default_cannot_be_deleted`
  (counter: leave the new source out of `types_in_settings`, the delete succeeds, red). Counter: make the step skip the
  per-type loop and the golden table goes red for the types with their own printer.
- [ ] **Step 2 to 5:** run the three files (red), implement, green with ruff, mypy; commit `feat(rules): migrate Grocy label settings into a default plus rules (#27)`.

### Task 15: Grocy's label route through the rule set

**Files:**
- Create: `backend/app/inbox/grocy_execute.py`
- Modify: `backend/app/api/routes/grocy_label.py` (`grocy_label_webhook`, `_target_printer`), `backend/app/schemas/webhook.py` or `schemas/grocy_label.py` (new answer model), `backend/tests/integration/test_grocy_label_webhook.py`, `test_grocy_sheet_label.py` (fixtures only)
- Test: `backend/tests/integration/test_grocy_label_rules.py`, `backend/tests/unit/inbox/test_grocy_execute.py`

**Interfaces:**
- Consumes: Tasks 3, 4, 12; `GrocySheetLabels.accept` and `PrintService.accept_deferred_job` unchanged.
- Produces: `GrocyLabelAccepted{job_id: UUID | None, outcome: Literal["printed","parked","mixed","skipped","duplicate","rejected"], item_ids: list[UUID], job_ids: list[UUID]}`
  as the route's `response_model` (the legacy `WebhookAcceptedResponse` and the two legacy routes stay untouched, B22);
  `execute.prepare(request, session, auth, decisions) -> list[PreparedDecision]` runs today's checks for every `print_now`
  decision first (unknown slug 503 before the access check, `check_printer_access` 403, disabled 503
  `grocy_label_printer_unavailable`, page printer without a valid sheet type 503 `grocy_label_sheet_type_unavailable`), so
  a 503 or 403 means nothing was parked or printed (the spec leaves mixed-decision failures open; this is the plan's call);
  `execute.run(prepared, *, label, payload, auth, ...) -> ExecutionResult`. Order in the route: token, switch, media type,
  bounded read, decode, `GROCY_SOURCE.extract_properties`, `load_rule_set`, `evaluate`, `resolve`, `prepare`, commit,
  content-error handling, then run. `inbox` decisions park a line built from the payload alone (`source_app=grocy`,
  `item_ref=grocycode_ref(code)`, `refreshable=false`, snapshot `to_raw_label()`, `origin=webhook`,
  `origin_detail="grocy"`, `origin_rule_id`, `intended_printer_id`) through `add_label_line`, no plugin call, no Grocy call.
  A content error never parks: it is recorded as today (a `failed` job on the first `print_now` target) or, when no decision
  prints now, answered `202` `rejected`. A repeat of the same body by the same key within 10 s (`DuplicateWindow`) changes
  nothing for parked decisions; print-now decisions keep today's behaviour. `job_id` stays (the first job, `null` when
  nothing printed). The existing Grocy tests keep every assertion; their fixtures seed old-style keys and call
  `seed_rules_from_legacy_settings` because the route no longer reads those keys.

- [ ] **Step 1: Write failing tests.** `test_migrated_installation_prints_exactly_as_before` (the existing suites, assertions unchanged);
  `test_inbox_decision_parks_from_the_payload_without_any_plugin_call` (plugin mock call count 0; answer within the 1.5 s
  budget, assert on elapsed time with a generous bound and on `outcome == "parked"`); `test_two_decisions_print_and_park`
  (`mixed`); `test_skip_rule_stores_nothing_and_answers_skipped`; `test_new_integration_defaults_to_the_inbox_on_any_printer_kind`;
  `test_repeated_parked_body_within_ten_seconds_parks_once` (`duplicate`; beyond 10 s it merges copies; counter: no window,
  two lines or two copies, red); `test_print_now_repeat_is_unchanged`; `test_content_errors_never_park` (not JSON, JSON array,
  unknown code, wrong type, missing name field, 1 MiB+1 body: no 5xx, nothing parked, `rejected` or a failed job as before);
  `test_unusable_print_now_printer_keeps_its_503_and_parks_nothing` (counter: turn it into a park, red);
  `test_token_never_appears_in_answer_logs_or_parked_line`; `test_job_id_present_when_something_printed_and_null_when_parked`;
  `test_inbox_only_key_is_still_refused_on_this_route` (ADR 0059 untouched); `test_page_printer_rule_prints_onto_a_sheet_and_inbox_rule_parks`.
- [ ] **Step 2 to 5:** run the new and the three existing Grocy files (red where new), implement, all green, ruff, mypy, `pnpm gen:api`; commit `feat(grocy): route label requests through the rule set (#27)`.

### Task 16a: Webhook call log, recording (M-c)

**Files:**
- Create: `backend/app/models/webhook_call.py`, `backend/alembic/versions/2026_12_13_0003-20261213i3_webhook_calls.py`, `backend/app/api/webhook_call_log.py`, `backend/app/observability/call_redaction.py`
- Modify: `backend/app/models/__init__.py`, `backend/app/main.py:812` (`install_webhook_call_log(app)` directly after `install_body_limit(app)`, so the recorder is outside the body limit and inside the access log), `backend/app/auth/dependencies.py` (`_authenticate` publishes `request.state.api_key_id`), `backend/app/api/dependencies/token_auth.py` (same), the handlers of `grocy_label.py`, `webhooks.py` and `inbox.py` (call `record`)
- Test: `backend/tests/integration/test_webhook_call_log.py`, `backend/tests/integration/test_migration_20261213i3.py`, `backend/tests/unit/test_webhook_call_redaction.py`

**Interfaces:**
- Produces: table `webhook_calls` with the fields of spec 9.3 plus `settlements` JSON nullable (used by Task 16b).
  `WebhookCallLogMiddleware` (pure ASGI) records **exactly** these requests, `POST` only: `/api/v1/webhook/grocy/label`,
  `/api/v1/webhook/grocy`, `/api/v1/webhook/spoolman` and `/api/v1/inbox/items`. Any other path under `/api/v1/webhook/`
  (a 404, an attacker-chosen path) and `PATCH`/`DELETE` on inbox items are not recorded. `/api/v1/inbox/items` is recorded only
  when the request carries `X-Label-Hub-Key` or no credential at all (no session cookie, no `Authorization`, no SSO
  header); a browser session, SSO or bypass add is the user's own click and is not recorded (spec 9.3: "made with an API
  key"). Every recorded request gets one row including 401, 403, 413, 415, 422, 429, 503. The body is teed while the app reads it
  (at most 32 KiB, `payload_truncated`; a body that is not JSON is not stored at all, only its size class; for a call
  refused before its body was read only the size class `≤ 1 KiB`, `≤ 64 KiB`, `≤ 1 MiB`, `> 1 MiB` and an allow-list of
  headers); the response status and first 2 KiB are teed on send; the row is written after the final body message and a
  failing write is logged and swallowed. `webhook_calls.record(request, *, integration=None, rule_id=None, inbox_item_ids=(),
  job_ids=(), outcome=None, reason=None)` lets a handler add what only it knows. `redact_payload(obj) -> tuple[object,
  list[str]]`: keys `token`, `key`, `secret`, `signature`, `password`, `authorization`, `auth`, `bearer`, `cookie` or ending in
  one of them become `"[redacted]"`, key-shaped values become `lh_pat_***` (`hide_key_shapes`), the query is stored without
  `token`. Retention at write time: older than 14 days gone, newest 2000, rows with no key id capped at 500 with 2 KiB payloads.

- [ ] **Step 1: Write failing tests.** `test_every_listed_route_records_including_rejected_calls_without_a_key_id`
  (401, 403, 413 over 2 MiB, 415, 422, 429, 503; the 413 is only recorded because the recorder sits outside the limit,
  counter: install it before the body limit, the 413 row is missing, red); `test_unknown_webhook_path_is_not_recorded`;
  `test_patch_and_delete_on_inbox_items_are_not_recorded`; `test_ui_session_adds_are_not_recorded` and
  `test_api_key_adds_are_recorded` (counter: record every POST there, the session row appears, red);
  `test_no_body_is_stored_for_a_call_refused_before_reading`; `test_non_json_body_is_not_stored`; `test_redaction_is_built_in`
  (token in a JSON field, in the query, in the path, key-shaped value in a text field, an `authorization` and a `cookie` field;
  counter: remove the redactor, the token appears, red); `test_payload_is_cut_at_32_kib_and_flagged`;
  `test_retention_14_days_and_2000_rows_at_write_time`; `test_unauthenticated_flood_evicts_nothing_authenticated`;
  `test_unknown_source_payload_is_cut_at_2_kib`; `test_user_agent_cut_to_200`; `test_log_write_failure_does_not_break_the_call`;
  `test_key_name_is_recorded_never_the_key`; duration and the source address after the trusted-proxy resolution.
  Migration M-c up and down on a populated database.
- [ ] **Step 2 to 5:** run the three files (red), implement, green, ruff, mypy `app/api app/observability`; commit `feat(webhooks): record webhook calls with built-in redaction (#27)`.

### Task 16b: Webhook call log, admin routes and settlements

**Files:**
- Create: `backend/app/api/routes/webhook_calls.py`, `backend/app/schemas/webhook_calls.py`
- Modify: `backend/app/inbox/claims.py` (`finish_print`), `backend/app/inbox/service.py` (`remove_lines`, `clear`), `backend/app/main.py`, `frontend/src/api/schema.gen.ts`
- Test: `backend/tests/integration/api/test_webhook_calls_api.py`, `backend/tests/integration/test_webhook_call_settlements.py`

**Interfaces:**
- Consumes: Task 16a table and `record`; `InboxItemRead`.
- Produces: `GET /api/v1/admin/webhook-calls` (admin; filters `integration`, `outcome`, `since`, `until`; page per ADR 0051) and
  `GET /api/v1/admin/webhook-calls/{id}` with `produced: {items:[{id,state}], jobs:[{id,state}]}` joined live (parked, claimed, a
  job's state); `note_settled(session, item_ids, final_state, job_ids)` appends to `settlements` of the rows naming those
  lines, so the viewer can show printed, removed or expired once the live line is gone (the live join comes first; this is
  the one thing the spec's live join cannot know, a spec amendment). This task adds the calls to `finish_print`,
  `remove_lines` and `clear`; Task 26 adds it to `expire_once`.

- [ ] **Step 1: Write failing tests.** `test_final_status_follows_a_parked_line_to_printed` (live join while parked, settlement
  after the print removed the line; counter: skip the `note_settled` call in `finish_print`, the viewer shows nothing, red);
  `test_removed_line_shows_removed`; `test_call_log_is_admin_only` (read and print keys 403); `test_filters_and_paging_by_link_header`;
  `test_detail_never_contains_a_token_or_key`; `test_list_and_detail_have_no_qr_payload`.
- [ ] **Step 2 to 5:** run the two files (red), implement, green, ruff, mypy, `pnpm gen:api`; commit `feat(webhooks): webhook log admin API and settlements (#27)`.

### Task 17: Frontend data layer, rename to Print inbox, `useCart` facade

**Files:**
- Create: `frontend/src/features/inbox/api.ts`, `frontend/src/features/inbox/selection.ts`
- Modify: `frontend/src/features/lookup/cart.ts` (same exported shape, server-backed), `frontend/src/api/events.ts` (`inbox.changed` and `inbox.expiring` invalidate `["inbox"]`), `frontend/src/app/router.tsx:162-170` (`/inbox` route; `/cart` redirects keeping `sheet` and `tray`), `frontend/src/shell/CartButton.tsx`, `frontend/src/shell/features.tsx`, `frontend/src/features/sheets/SheetDetail.tsx:326`, `frontend/src/features/sheets/print/plan.ts:41`, `frontend/src/features/integrations/ItemList.tsx:213`, `frontend/src/features/lookup/ItemView.tsx`
- Move: `frontend/src/features/lookup/CartPage.tsx` to `frontend/src/features/inbox/InboxPage.tsx` with `CartPage.test.tsx`, `CartLayout.test.tsx`, `cartPreviews.ts` (+ test) and `useCartCheck.ts` (+ test) (`git mv`); Task 19 rewrites the last two onto the Task 10a routes
- Test: `frontend/src/features/inbox/api.test.tsx`, `selection.test.ts`, `frontend/src/features/lookup/cart.test.tsx`, `frontend/src/api/events.test.ts`, `frontend/src/app/router.inbox.test.tsx` (new), `frontend/src/shell/CartButton.test.tsx`

**Interfaces:**
- Consumes: Tasks 6 to 8, 10 and 10a schemas (`schema.gen.ts`).
- Produces: `useInbox(): UseQueryResult<InboxRead>` (key `["inbox"]`), `useInboxMutations()` (`add`, `setCopies`, `setLayout`, `remove`,
  `clear`, each sending the line's `version`, a `409` refetches; `add` sends a fresh `idempotency_key` (random UUID) per user
  action, so a retry is safe and a second click on the same item adds a second copy); `selection.ts`: `readSelection(): Set<string> | null`,
  `writeSelection(ids: Set<string>)` (localStorage key `lph.inbox.selection`, wrapped in try/catch),
  `pruneSelection(selected, existingIds)`, `useSelection(lines)` (default all selected when nothing is stored; lines that
  arrive through SSE after the first load are not selected, B27); `useCart(): Cart` keeps `items`, `add`, `remove`,
  `setCopies`, `setContentType` (now a PATCH of the line's `layout`), `clear`, `print` so the item view's "Add to cart" swaps implementation only, its label reads "Add to print inbox";
  the badge counts **lines**; Tasks 17 to 20 are one unit for the sheet path: until Task 20 the page's sheet section (the old
  `SheetSection`) receives only the refreshable lines mapped to `CartItem` and the page says the other lines are not
  printable onto sheets yet; `/cart` and `/cart?sheet=X&tray=Y` redirect to `/inbox` with the same search.
  Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native.

- [ ] **Step 1: Write failing tests.** `redirects /cart and keeps sheet and tray`; `useInbox refetches on inbox.changed`;
  `a 409 on copies refetches and keeps the typed value`; `selection roundtrips through lph.inbox.selection`; `selection
  prunes ids that no longer exist`; `all selected by default, SSE arrivals are not`; `storage failure does not break the
  page`; `the badge counts lines and says 99+ above 99`; `the icon's label says Print inbox, empty and with items`;
  `useCart().add posts to the server and no longer writes lph.cart`; `two clicks on the same item add two copies`;
  `setContentType sends a PATCH with the layout and the version`.
  Counter-tests: make the redirect drop `search` and the sheet-link test goes red; write `lph.cart` again in `add` and the last test goes red; reuse one idempotency key per item and the second click is dropped, so `two clicks...` goes red.
- [ ] **Step 2: Run** `pnpm vitest run src/features/inbox src/features/lookup/cart.test.tsx src/api/events.test.ts src/app/router.inbox.test.tsx src/shell/CartButton.test.tsx`; red.
- [ ] **Step 3: Implement**; every text that said "Cart" says "Print inbox"; fix the existing tests' strings, assertions otherwise unchanged.
- [ ] **Step 4: Run** the same plus `pnpm lint`, `pnpm typecheck`, `pnpm i18n:extract`, fill `de`, `pnpm i18n:compile`.
- [ ] **Step 5: Commit** `feat(inbox): server-backed print inbox data layer and rename (#27)`.

### Task 18: Migration from `localStorage`

**Files:**
- Create: `frontend/src/features/inbox/migrate.ts`
- Modify: `frontend/src/features/inbox/InboxPage.tsx` (note "N items from this browser could not be moved yet")
- Test: `frontend/src/features/inbox/migrate.test.ts`

**Interfaces:**
- Produces: `migrateLocalCart(client): Promise<"none" | "done" | "failed">`; keys `lph.cart`, `lph.cart.migrated`, `lph.device`
  (random id made once). Runs on the first load of any page that uses `useCart()` when `lph.cart` has lines and
  `lph.cart.migrated` is absent; sends them to `POST /inbox/import`; after a `2xx` writes `lph.cart.migrated` and removes
  `lph.cart`; on any error keeps `lph.cart` and tries again on the next load. The `storage`-event sync of the old cart is gone.

- [ ] **Step 1: Write failing tests.** `derives one key per line from device id, app and id`; `removes lph.cart only after a 2xx`
  (counter: remove before the request, an error loses the cart, red); `keeps lph.cart and shows the note on an error`;
  `a second tab with the same device id imports once`; `lph.device roundtrips and survives a storage failure`;
  `junk in lph.cart is ignored`; `nothing to migrate sends no request`.
- [ ] **Step 2 to 5:** `pnpm vitest run src/features/inbox/migrate.test.ts` (red), implement, green with lint, typecheck, i18n; commit `feat(inbox): move the local cart to the server on first load (#27)`.

### Task 19: The Print inbox page (list, selection, tape print, states)

**Files:**
- Modify: `frontend/src/features/inbox/InboxPage.tsx`, `frontend/src/features/inbox/cartPreviews.ts`, `frontend/src/features/inbox/useCartCheck.ts` (renamed `useInboxCheck.ts`); Create: `frontend/src/features/inbox/InboxLine.tsx`
- Test: `frontend/src/features/inbox/InboxPage.test.tsx`, `InboxLine.test.tsx`, `CartLayout.test.tsx` (moved, adapted), `cartPreviews.test.ts`, `useInboxCheck.test.tsx`

**Interfaces:**
- Consumes: Tasks 17 and 18, `POST /inbox/print/{printer_key}` (Task 10), `PATCH /inbox/items/{id}` (Task 7), `/inbox/preview` and `/inbox/check` (Task 10a), `PrinterPicker`, `useLabelLayout`, `useSession`.
- Produces: the page of mockups P3-1 and P3-10: per line checkbox, name linking to the hub's own item view by encoded
  `(app, item_ref)` (never an upstream link), app and id, origin badge "from <app>" for `webhook`, copies stepper, Remove,
  badges (Incomplete, Source unreachable, Deleted at source, Expires in N days, Image W x H px), a header tri-state box,
  "Clear selection" while anything is selected, whole-row toggle (not the name link, copies field or Remove), 44 px targets,
  Space toggles a focused row, one tab stop with arrow keys (roving focus, B26); "Print 7 of 12 labels" counting copies,
  disabled with nothing selected and with "At most 500 labels per print" above 500; read-only sessions see the list, can add
  and select, get no print button, copies fields or Remove, and a line saying printing needs a print key; image lines show a
  thumbnail (fixed `alt`), the note "Printing images arrives with the compatible endpoint" and a disabled checkbox; empty,
  full (500), claim ("another device is printing these lines") and unreachable states; on a phone the printer comes first and
  a sticky bottom bar (safe-area insets) holds the count, "Clear selection" and the print button, never together with the
  panel. A `409 inbox_item_changed` refetches and keeps the user's value with a note.
  Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native, break-ui.

- [ ] **Step 1: Write failing tests.** `renders upstream text as text everywhere` (a title `<img src=x onerror=alert(1)>`,
  right-to-left marks and a 500-character name in the list, aria labels and the print button; no element created, text content
  equal to the input); `the name link goes to the item view and never to upstream`; `tri-state header: all selected clears`;
  `Space toggles the focused row, arrow keys move focus`; `the whole row toggles but the copies field and Remove do not`;
  `print button names count and total in labels`; `over 500 labels is disabled with its reason`;
  `read-only: no print button, no copies, no remove, and says why`; `a claim error shows the other-device message`;
  `image line is not selectable and shows its thumbnail`; `a copies edit sends the version and a 409 keeps the typed value`;
  `print sends only the selected ids and versions and clears them from the selection`;
  `the preview panel draws one preview per layout through the server route, also for a line with no lookup` (the cart's panel
  of mockup P3-1, kept); `check flags show per line and never show a qr payload` (replaces `useCartCheck`);
  `the per-line Layout select sends a PATCH with layout and version`; `copies edits are debounced into one request`;
  `after a 409 the page takes the new version from the refetch` (a claim bumps the version);
  `the note "N labels expired and were removed" shows from the inbox_expired notice` (mockup view `expiring`).
  Counter-tests: render the title through `dangerouslySetInnerHTML` and `renders upstream text as text everywhere` goes red; make the copies field toggle the row and the row-toggle test goes red.
- [ ] **Step 2 to 5:** `pnpm vitest run src/features/inbox` (red), implement to the PNGs `p3-01-cart-inbox-*`, `p3-10-states-*`; green with lint, typecheck, i18n; commit `feat(inbox): print inbox page with selection and tape print (#27)`.

### Task 20: Sheet preview from the selection, scan to sheet

**Files:**
- Create: `frontend/src/features/inbox/InboxSheetSection.tsx`
- Modify: `frontend/src/features/sheets/print/SheetSection.tsx` only to extract the shared sheet and tray choice block as a component both use (move, tests unchanged; the item view keeps `SheetSection`), `frontend/src/features/sheets/SheetDetail.tsx:326`, `frontend/src/features/inbox/InboxPage.tsx`
- Test: `frontend/src/features/inbox/InboxSheetSection.test.tsx`, `frontend/src/features/sheets/SheetDetail.test.tsx`, existing `SheetSection*.test.tsx` stay green

**Interfaces:**
- Consumes: Task 11 routes, helpers of `features/sheets/print/plan.ts` (`judgeSheet`, `fittingFirst`, `pickTray`, `freeOf`, `placementFor`), `useDebounced`.
- Produces: `<InboxSheetSection lines selection printer preselectedSheet preselectedTray />`: a debounced (400 ms) call of the inbox
  preview on selection, copies or accepted-snapshot change, one request for three quick changes; the picture with cell
  numbers and the list "Cell 14 → Grocy · Oat milk" (`item_map`, numbered copies "Oat milk (2/3)") with two-way highlight
  (hover, focus, tap); "Next sheet" with "n of m copies" and "Not printable here" with reasons; used, reserved, new cells,
  sheet ID and feed mark stay distinct, cell numbers use the token of #249 and the legend "1 = cell number (not printed)";
  "snapshot" marker on lines that would print from the snapshot; button "Print 9 of 12 labels onto L4736-0012" counting placed
  labels; `expected_cells` sent back, `409 plan_changed` shows the new plan. The sheet page gets the action "Print N labels
  onto this sheet" (N is the device's selection) linking to `/inbox?sheet=<code>`, hidden with an empty-inbox variant.
  On `/inbox?sheet=<code>` the printer preselects the page printer that last printed onto the sheet, else the lines'
  `intended_printer_id`, else the only usable page printer, and the preview shows the selection at once.
  Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native.

- [ ] **Step 1: Write failing tests.** `one preview request for three quick changes`; `cell list and picture agree and highlight both ways`;
  `next sheet shows n of m copies and the lines stay selected`; `not printable lists the reason`; `the print button counts placed
  labels only`; `plan_changed shows the new plan and asks again`; `sheet page shows the action with the selected count and the empty variant`;
  `the sheet preselects from the link, then the last printer, then intended printer, then the only page printer`;
  `a discarded or unknown sheet keeps today's notes`; `upstream text in the cell list is text`.
  Counter-tests: drop the debounce and the one-request test goes red; ignore `plan_changed` and its test goes red.
- [ ] **Step 2 to 5:** run these files plus `src/features/sheets/print` (red for new), implement to `p3-02-*` and `p3-03-*`, green, lint, typecheck, i18n; commit `feat(inbox): sheet preview from the selection and scan to sheet (#27)`.

### Task 21: Rules page, editor and settings navigation

**Files:**
- Create: `frontend/src/features/settings/rules/{RulesPage.tsx,RuleEditor.tsx,ruleSummary.ts,api.ts}`
- Modify: `frontend/src/app/router.tsx` (settings children `/rules`, `/rules/test`, `/rules/$integration/$rule`, `/webhook-log`), `frontend/src/shell/features.tsx` and `shell/labels.ts` (`SETTINGS_SECTIONS` gains "Print rules" after Integrations and "Webhook log" after Jobs: eight sections), `PhoneMenu`
- Test: `frontend/src/features/settings/rules/*.test.tsx`

**Interfaces:**
- Consumes: Task 13 (`GET /print-rules` answers the whole page).
- Produces: `/settings/rules` with a collapsible group per integration (name, count, "Add rule"), rows with drag handle **and**
  move up/down buttons, enable switch, summary sentence from `ruleSummary(rule, source, printers)` ("Grocy · label type is
  stock entry · print now on *Printer A*, layout *3 lines*") or its name, badges (Migrated from Grocy label settings, Preset,
  Never reached, Do not print), the default as the last, non-draggable row "Otherwise"; the editor is a real page
  (`/settings/rules/$integration/$rule`, `new` creates): optional name, conditions (property, operator typed by the property
  type, value control typed by the property: enum multi-select, text, number), "Add condition", segmented "Print / Do not print",
  one to four decision cards (target, printer or "Integration default", sheet type only for print now on a page printer, layout,
  copies), a live sentence, validation text per field, Save disabled with its reason; no cut control (B8); a stale version
  shows "The rules changed. Reload." with a button. With the on-screen keyboard open the focused field and the Save/Cancel bar
  stay visible; condition rows stack on a phone. Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native, break-ui.

- [ ] **Step 1: Write failing tests.** `groups per integration, default row last and not draggable`; `move buttons reorder and send the order with the version`;
  `drag reorder sends the same order`; `operators follow the property type` (enum, text, number, bool); `value controls follow the type`;
  `summary sentence for one and two decisions and for do not print`; `Save is disabled with the reason`; `skip hides the decision cards`;
  `five decisions cannot be added`; `409 rules_changed offers a reload and keeps the draft`; `upstream-like text in a rule name renders as text`;
  `a missing printer shows a warning, not a crash`; `settings navigation lists eight sections in the mockup's order`.
  Counter-test: leave the `version` out of the order request and the fake API's 409 turns `move buttons reorder...` red.
- [ ] **Step 2 to 5:** `pnpm vitest run src/features/settings/rules src/shell` (red), implement to `p3-05-*` and `p3-06-*`; green, lint, typecheck, i18n; commit `feat(rules): rules page and editor (#27)`.

### Task 22: Rule tester and the Grocy Labels tab

**Files:**
- Create: `frontend/src/features/settings/rules/RuleTester.tsx`
- Modify: `frontend/src/features/settings/integrations/LabelsTab.tsx`, `frontend/src/features/settings/GrocyLabelSettings.tsx`, `frontend/src/features/settings/grocyLabel.ts`
- Test: `frontend/src/features/settings/rules/RuleTester.test.tsx`, `frontend/src/features/settings/GrocyLabelSettings.test.tsx`, `grocyLabel.test.ts`

**Interfaces:**
- Consumes: `POST /print-rules/test` (Task 13), `GET`/`PUT /print-rules/grocy/default`, the call log list (Task 16b) for "From call log".
- Produces: `/settings/rules/test` with three input modes (Sample values from the property definitions, Paste payload, From call
  log), the result of mockup P3-7 (extracted properties, every rule with match or first failing condition, the winner or
  "default", decisions in words, warnings, the "do not print" result) and the statement that nothing is printed or parked; the
  Grocy `labels` tab (id kept, B37) keeps the enable switch, `grocyConfigBlock` and the dedicated-key advice (ADR 0059 item 10),
  replaces the per-type table with the default decision (target, printer, sheet type for a page printer, layout), a read-only
  ordered summary of Grocy's rules with "Edit rules" linking to the central page filtered to Grocy, a note that the old
  settings were moved, and the last five calls with a link to the log. Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native.

- [ ] **Step 1: Write failing tests.** `sample values form comes from the property definitions`; `paste payload runs the server extraction (no client parsing)`;
  `shows the first failing condition per rule`; `renders the skip result`; `payload text with markup renders as text`;
  `from call log lists recorded calls and fills the payload`; `Grocy tab saves the default with its version`;
  `the page printer shows the sheet type field and a tape printer hides it`; `the rule summary links to the filtered rules page`;
  `the config block and key advice are unchanged` (existing assertions moved, not weakened).
  Counter-test: parse the pasted payload in the browser and `paste payload runs the server extraction` goes red (no request is sent).
- [ ] **Step 2 to 5:** run the three files (red), implement to `p3-07-*` and `p3-08-*`, green, lint, typecheck, i18n; commit `feat(rules): rule tester and the Grocy default tab (#27)`.

### Task 23: Webhook call log page

**Files:**
- Create: `frontend/src/features/settings/webhooklog/{WebhookLogPage.tsx,WebhookCallDetail.tsx,api.ts}`
- Test: `frontend/src/features/settings/webhooklog/*.test.tsx`

**Interfaces:**
- Consumes: Task 16b routes. Produces `/settings/webhook-log` (admin) of mockup P3-9: table with time, route, key name, outcome,
  live final status, a rejected call highlighted, filters (integration, outcome, time range), paging by the `Link` header; the
  detail view with the payload rendered as text, the hub's answer and links to the produced line or job; the redaction
  note ("redacted fields: ..."). Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native, break-ui.

- [ ] **Step 1: Write failing tests.** `payload with markup renders as text`; `rejected call is highlighted and keeps its status text`;
  `final status comes from the live join and falls back to the settlement`; `filters build the query and page by the Link header`;
  `redacted paths are listed`; `non-admin sees the admin message`; `long payload is shown cut with its flag`.
  Counter-test: prefer the settlement over the live join and the final-status test goes red.
- [ ] **Step 2 to 5:** `pnpm vitest run src/features/settings/webhooklog` (red), implement to `p3-09-*`, green, lint, typecheck, i18n; commit `feat(webhooks): webhook log page (#27)`.

### Task 24: Refresh and accept (M-d)

**Files:**
- Create: `backend/app/inbox/refresh.py`, `backend/app/api/routes/inbox_refresh.py`, `backend/alembic/versions/2026_12_13_0004-20261213i4_inbox_refreshes.py`
- Modify: `backend/app/models/inbox.py` (`InboxRefresh`, `InboxRefreshItem`), `backend/app/models/__init__.py`, `backend/app/main.py`
- Test: `backend/tests/integration/api/test_inbox_refresh.py`, `backend/tests/unit/inbox/test_refresh.py`, `backend/tests/integration/test_migration_20261213i4.py`

**Interfaces:**
- Consumes: `lookup_snapshot`, `InboxItem`, `inbox_summary`, the render path of `POST /api/v1/render/preview`.
- Produces (scope `print` unless noted): `POST /inbox/refresh` body `{item_ids?}` answering `{refresh_id, expires_at, summary:{total,
  changed, unchanged, unavailable, deleted, no_source}, items:[{item_id, item_version, status, changes:[{field, before, after}]}]}`
  (only refreshable lines are looked up through the gate under one deadline; `409 refresh_running` for a second run; **no
  snapshot is written**; `changes` lists only differing fields, list rows compared per row, field labels from a fixed mapping
  per source with the key as fallback; `qr_payload`, and the `qr_payload` of any listing item, never appear in `changes`: a
  changed link is the flag `link_changed` without values, ADR 0033; candidates are built by `to_snapshot`); `GET /inbox/refresh/{refresh_id}/items/{item_id}/render?side=before|after&printer=&sheet_type=`
  (`read`, PNG from stored or candidate data, never candidate data to the client); `POST /inbox/refresh/{refresh_id}/accept`
  body `{items:[{item_id,item_version}]}` or `{all:true}` writing the stored candidate of each named `changed` line, bumping
  `version`, setting `snapshot_at`, publishing `inbox.changed reason=accepted`; errors `409 inbox_item_changed` (nothing
  written), `409 refresh_expired`, `404 refresh_not_found`, `422 not_changed`. Rows live 15 minutes and are deleted at expiry.
  M-d adds `inbox_refreshes` and `inbox_refresh_items`.

- [ ] **Step 1: Write failing tests.** `test_refresh_never_writes_a_snapshot` (counter: write the candidate during refresh, red);
  `test_diff_lists_only_changed_fields`; `test_no_source_lines_are_counted_apart_and_not_as_changed`; `test_unreachable_and_deleted_are_flagged_separately`;
  `test_accept_all_writes_exactly_the_changed_lines`; `test_accept_after_an_edit_is_409_and_writes_nothing` (counter: skip the
  version check, red); `test_accept_takes_ids_never_data` (a body with extra data fields is 422); `test_diff_never_contains_a_qr_payload`
  (a changed `web_url` makes `qr_payload` differ; read and print keys; counter: serialise the raw candidate, the key appears, red); `test_second_refresh_is_409_while_running`;
  `test_expired_refresh_is_409`; `test_render_serves_before_and_after_for_page_and_tape_printers`; `test_read_key_can_render_but_not_accept`;
  upstream and network errors become `unavailable`; M-d up and down on a populated database.
- [ ] **Step 2 to 5:** run the three files (red), implement, green, ruff, mypy, `pnpm gen:api`; commit `feat(inbox): refresh and accept (#27)`.

### Task 25: Refresh and diff UI

**Files:**
- Create: `frontend/src/features/inbox/refresh/{RefreshBar.tsx,DiffView.tsx,api.ts}`
- Modify: `frontend/src/features/inbox/InboxPage.tsx`
- Test: `frontend/src/features/inbox/refresh/*.test.tsx`

**Interfaces:**
- Consumes: Task 24. Produces the "Refresh data" button (print scope), the summary "4 of 12 changed · 1 unreachable · 1 deleted at the source",
  per-line badges, the detail with before and after rendered labels side by side (stacked on phones, a full-height sheet) and a
  field diff of changed fields only, per line Accept and Keep (Keep is client-only), "Accept all changes" without per-item
  confirmation, "Keep all", the preview rebuilding after an accept, `409` text "This item changed since the refresh. Refresh again." with
  the button, the explanation for `snapshot` mode. Values are text nodes with `overflow-wrap: anywhere`.
  Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native, break-ui.

- [ ] **Step 1: Write failing tests.** `summary sentence uses plural for each count`; `diff shows only changed fields with old struck and new marked`;
  `accept sends ids and versions, accept all sends all:true`; `keep sends nothing`; `a 409 shows the refresh-again message and offers the button`;
  `the preview request is repeated after an accept`; `before and after values with markup render as text`; `snapshot mode explains that refreshing is the only way data changes`;
  `read-only sessions have no refresh button`; `a failed refresh shows the error state and keeps the list` (mockup view
  `refresh-failed`).
  Counter-test: make Keep send a request and `keep sends nothing` goes red.
- [ ] **Step 2 to 5:** `pnpm vitest run src/features/inbox/refresh` (red), implement to `p3-04-*`, green, lint, typecheck, i18n; commit `feat(inbox): refresh and diff UI (#27)`.

### Task 26: Expiry, its warning and the notice

**Files:**
- Create: `backend/app/inbox/expiry.py`
- Modify: `backend/app/services/cleanup_task.py` (`_run_once` calls `expire_once`), `backend/app/main.py` (pass settings, bus and session factory), `backend/app/api/routes/notices.py`, `backend/app/schemas/notices.py` (`inbox_expired` kind, optional `count`), `backend/app/seed/sheet_seed.py` (notice writer, `NOTICES_KEY`)
- Test: `backend/tests/unit/inbox/test_expiry.py`, `backend/tests/integration/api/test_notices.py`, `backend/tests/unit/services/test_cleanup_task.py`

**Interfaces:**
- Produces: `async expire_once(session_factory, *, store, bus, now) -> ExpiryResult(warned, removed)`: lines whose
  `expires_at` is at most `inbox.expiry_warning_days` away and `expiry_warned_at` is null get it set once and one
  `inbox.expiring` event; lines at or past `expires_at` are removed (settled `expired`, `note_settled`), one
  `inbox.changed reason=expired` is published and one notice `inbox_expired` `{count, at}` is written to `internal.notices`;
  `SheetTypeNotice.kind` gains `"inbox_expired"` and `count: int | None = None` (additive; an older image skips the kind in `_parse`).
  A line never disappears without a warning, the event or the notice. `expire_once` is also the scheduled purge: it runs
  `idempotency.purge(days=inbox.idempotency_days)`, deletes `inbox_refreshes` and their items past `expires_at`, deletes
  `inbox_images` rows no line references, and removes expired lines through `service.delete_lines` (their image rows with
  them) and `note_settled`.

- [ ] **Step 1: Write failing tests.** `test_warns_once_per_line` (second run warns nothing); `test_line_at_exactly_the_warning_boundary_is_warned`;
  `test_line_at_exactly_expires_at_is_removed_with_event_and_notice` (counter: remove without the notice, red);
  `test_merge_does_not_postpone_removal`; `test_removal_settles_idempotency_and_the_call_log`; `test_notice_is_listed_by_the_notices_route`;
  `test_unknown_notice_kind_is_skipped_by_an_older_parser` (feed the old `_parse` model a record of the new kind);
  `test_expiry_failure_is_logged_and_the_cleanup_loop_continues`; `test_settled_idempotency_is_purged_after_the_retention`;
  `test_expired_refresh_rows_are_deleted`; `test_orphan_image_rows_are_deleted` (counter: do not call the purge, the rows remain, red); `test_expiry_warning_days_setting_applies_without_restart`.
- [ ] **Step 2 to 5:** run the three files (red), implement, green, ruff, mypy, `pnpm gen:api`; commit `feat(inbox): expiry warning, removal and notice (#27)`.

### Task 27: Notifications and the Print inbox settings block

**Files:**
- Modify: `frontend/src/features/notifications/derive.ts` (`DeriveInput.inbox`, kind `inbox`), `frontend/src/features/notifications/useNotifications.ts` (builds `DeriveInput`), `useEntryText.ts` and `NotificationCentre.tsx` (the new entry texts), `frontend/src/features/settings/sections.tsx` (the Jobs page gets a "Print inbox" `Section`)
- Test: `frontend/src/features/notifications/derive.test.ts`, `useEntryText.test.tsx`, `frontend/src/features/settings/settings.test.tsx`

**Interfaces:**
- Consumes: `summary` of `GET /inbox` (Tasks 6, 17), `GET /api/v1/notices` (Task 26), the settings keys of Task 3.
- Produces: entries `inbox:waiting:<labels>` "N labels wait in the print inbox" (info, target `/inbox`),
  `inbox:expiring:<labels>` "N labels expire in 3 days or less" (warning), the notice entry "N labels expired and were removed"
  (a changed count is a new entry id, as the centre's convention has it); the settings block "Print inbox" (no new
  navigation section, the nav stays at eight) on the Jobs page for max labels, expiry days, warning days, idempotency days,
  image storage (MiB) and freshness with a short explanation of each choice.
  Skills: taste-skill:design-taste-frontend, emil-design-eng, mobile-native.

- [ ] **Step 1: Write failing tests.** `waiting counts labels of non-ui lines`; `expiring entry uses the summary`; `a changed count is a new entry`;
  `expired notice becomes an entry with its count`; `entries link to /inbox`; `the settings block saves each key and shows server validation text`;
  `freshness choices carry their explanation`.
  Counter-test: count lines instead of labels for `waiting` and the count test goes red.
- [ ] **Step 2 to 5:** run the two files (red), implement to `p3-11-*`, green, lint, typecheck, i18n; commit `feat(inbox): notification entries and inbox settings (#27)`.

### Task 28: Replay of a recorded call (last and cuttable, B36)

**Files:**
- Modify: `backend/app/api/routes/webhook_calls.py`, `backend/app/schemas/webhook_calls.py`, `frontend/src/features/settings/webhooklog/WebhookCallDetail.tsx`
- Test: `backend/tests/integration/test_webhook_call_replay.py`, `frontend/src/features/settings/webhooklog/replay.test.tsx`

**Interfaces:**
- Produces: `POST /api/v1/admin/webhook-calls/{id}/replay` (admin) for a record rejected for a configuration reason (503 printer
  unavailable, sheet type unavailable): re-runs the stored payload through the **current** rules, the UI asks for a
  confirmation, the route refuses a record whose redaction replaced a non-credential field (`422 replay_not_possible`) any
  authentication failure and any record whose original key had a non-empty `allowed_printer_ids` (the replay runs with the
  admin's credentials and would widen that key's printer access), and the new record links to the old one (`replay_of`). If cut, delete this task and the replay
  action in Task 23's mockup states; nothing else depends on it.

- [ ] **Step 1: Write failing tests.** `test_replay_runs_the_stored_payload_through_current_rules`; `test_replay_refuses_auth_failures`; `test_replay_refuses_a_record_of_a_printer_restricted_key`;
  `test_replay_refuses_a_payload_with_a_redacted_content_field` (counter: replay it, red); `test_new_record_links_to_the_old_one`;
  `test_replay_needs_admin`; UI `replay asks for confirmation and shows the new record`.
- [ ] **Step 2 to 5:** run both files (red), implement, green, lint, mypy, `pnpm gen:api`, i18n; commit `feat(webhooks): replay a rejected call (#27)`.

### Task 29: End to end, mobile keyboard and screenshots

**Files:**
- Create: `frontend/e2e/inbox.spec.ts`, `frontend/e2e/rules.spec.ts`
- Modify: `backend/tests/e2e_app.py` only if a fake upstream or webhook source needs seeding
- Test: the two specs

**Interfaces:**
- Consumes: Tasks 17 to 28 against the fake printers and upstreams of the e2e app.
- Produces the flows of spec section 15: two browser contexts see each other's adds without a reload; a Grocy webhook parked
  by a rule appears in the inbox with a notification; scan the sheet code, open the sheet page, "Print N labels onto this
  sheet", the line is gone and the cells are used; a partial print keeps unselected lines after a reload; the rule editor and
  the call log work with a **short viewport** (390 x 500) with the focused field, the first option and Save in view; light and
  dark screenshots at 1280 and 390 px for inbox, preview, diff, rule list, editor and tester are artifacts, not a gate.

- [ ] **Step 1: Write the specs** (`inbox: two contexts stay in sync`, `inbox: a parked Grocy label shows up with a notification`,
  `inbox: scan to sheet prints and removes the line`, `inbox: unselected lines survive a partial print and a reload`,
  `inbox: sheet preview keeps its controls visible with the keyboard open`, `rules: editor and tester stay usable on a short viewport`,
  `rules: a skip rule stops a webhook from printing`).
- [ ] **Step 2: Run** `cd frontend && pnpm e2e e2e/inbox.spec.ts e2e/rules.spec.ts`; expected: failures only where a task left a gap; fix at the owning task's code.
- [ ] **Step 3: Counter-test:** break the SSE mapping for `inbox.changed` and `two contexts stay in sync` goes red.
- [ ] **Step 4: Run** the two specs green; `pnpm lint`.
- [ ] **Step 5: Commit** `test(inbox): end-to-end flows and short-viewport checks (#27)`.

### Task 30: UI acceptance pass

**Files:** the P3 UI files of Tasks 17 to 27 as findings require.

**Interfaces:** none new.

- [ ] **Step 1:** Load `impeccable:impeccable`, `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native`. Run the app against
  the e2e fixtures and compare the screens with the approved PNGs (P3-1 to P3-11, light and dark, 1280 and 390 px, German strings).
- [ ] **Step 2:** List the material findings (contrast, focus rings, 44 px targets, truncation, motion that ignores reduced motion,
  German text length) and fix each in its owning component with a test where a test can see it.
- [ ] **Step 3:** Run the changed tests, `pnpm lint`, `pnpm typecheck`, `pnpm i18n:compile`.
- [ ] **Step 4: Commit** `fix(ui): print inbox acceptance pass (#27)`.

### Task 31: Documentation

**Files:**
- Move and rewrite: `website/src/content/docs/using/cart.mdx` to `print-inbox.mdx` and `de/using/cart.mdx` to `print-inbox.mdx`; `website/astro.config.mjs:73` (sidebar slug) plus a `redirects` entry `/using/cart` to `/using/print-inbox`; links in `using/sheets.md` (EN and DE)
- Modify: `website/src/content/docs/integrations/{webhooks.md,grocy.mdx}` (EN and DE), `admin/api-keys.md` (scope `inbox`), `admin/security.md` (call log, redaction), `reference/configuration.md` (the six `inbox.*` settings), `using/notifications.mdx`
- Create: `website/src/content/docs/admin/upgrades/to-1-9-0.md` (EN and DE), `docs/learnings/` notes only if a measurement was made
- Test: the website build and link check (`pnpm --dir website build`), `backend/tests/unit/test_docs_paths.py`

**Interfaces:** none; the release notes name: the cart moves to the server on first visit, read-only sessions can add and select
but not print, the Grocy label settings are now a default plus rules (and where to find them), the legacy webhook routes are
unchanged, the route is `/inbox` and `/cart` redirects.

- [ ] **Step 1:** Write the pages in English and German (real umlauts), with `Screenshot` components using the artifacts of Task 29.
- [ ] **Step 2: Run** `pnpm --dir website build` and `pytest backend/tests/unit/test_docs_paths.py -q`; expected: no broken links, paths resolve.
- [ ] **Step 3: Commit** `docs: print inbox, rule set and webhook log (#27)`.

### Task 32: ADRs and register rows (controller, owner side)

Written by the controller before the merge, not by a task agent. Files: `docs/decisions/0074-server-side-print-inbox.md`,
`docs/decisions/0075-one-rule-set-for-all-integrations.md` (the next free numbers at the time of writing), a third short ADR
`docs/decisions/0076-the-scope-chain-gains-inbox-below-read.md` if the maintainer accepts the spec's proposal (section 18),
`docs/decisions/README.md` index rows, `docs/decisions/register.md` rows (next free `D` labels; `test_decision_register.py` and
`test_adr_index.py` must pass), and `ADR 0046` header only (`Superseded by` for item 8, nothing else rewritten). English, one
screen each, the template of `docs/decisions/_template.md`.

- [ ] **ADR "Server-side print inbox"** (supersedes 0046 item 8, adjusts 10 and 11): the inbox is the cart; a line holds label
  data or an image; one inbox per hub; every label line keeps a snapshot; freshness `snapshot | fresh | fresh_with_fallback`
  and lines without a source print as stored; 500 labels counting copies, 30-day expiry never silent, idempotency; selection
  stays per device; lines leave when the hub accepts the print; claims in the database; `Related` 0053, 0059.
- [ ] **ADR "One rule set for all integrations"** (replaces decision 2 of the 2026-11-09 inbox design): integration default plus
  ordered rules per integration, AND conditions, first match wins, missing property never matches, one to four decisions or
  "do not print", tagged layout, no regular expressions, a newly set-up integration parks, an update keeps today's behaviour,
  the Grocy label route stays print-scope (0059 untouched), `cut` reserved for P5.
- [ ] **Register rows:** the inbox decision, the rule-set decision, `inbox` scope may only add, the call log records every
  webhook call with redaction built in (14 days / 2000 rows); plus the scope-chain ADR if accepted.
- [ ] **State in the ADRs:** a two-decision rule whose print-now printer is unusable loses its park half too (all print-now
  pre-checks run before anything is stored); `GET /inbox` shows `intended_printer_id` to every read credential (an id, not a
  name); the call log's `settlements` column amends spec 9.3 (the live join cannot show what happened to a line that is gone).
- [ ] **Milestone ADR check** (milestone design section 4): confirm both ADRs are merged before the P3 PR merges.
