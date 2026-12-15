<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P5a Kept Label Webhook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Receive Kept's signed `label.print` deliveries, route each one through the Kept rule set to a roll, tape or sheet printer or into the print inbox, and let an admin set it all up on the Kept settings page, so the operator can test Kept to Labelyard to printer on a 1.9.0 release candidate.

**Architecture:** One public route `POST /api/v1/webhook/kept/label` authenticates by the `Kept-Signature` HMAC alone (no hub key), accepts each delivery at most once (reserve-first records in `inbox_idempotency`, no migration), builds the label per decision from the payload with the same pure functions as the P4 Kept plugin, and executes the rule set's decisions through a source-neutral part extracted from the Grocy route plus a Kept-specific park and accept path. Test deliveries authenticate fully and then stop. Settings, secret rotation and the setup UI live in a new `webhook` tab of the Kept settings page; the secret keys live under `webhooks.kept_label.*`, outside the Kept integration's URL binding.

**Tech Stack:** FastAPI, pydantic, SQLModel (no new migration), `hmac`/`hashlib`, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md` (approved 2026-12-15). "Spec 6.3" means its section 6.3. **Mockups:** `docs/designs/1.9.0/p5a-01` to `p5a-03b` (approved 2026-12-15; PR #544). **Closes:** #489 with this package; job grouping, the compartment move and per-job previews are #543 (milestone 1.10.0, needs keptinventory/kept#421) and are not built here.
**Builds on:** P3 (merged) and the P4 Kept part, which **lands as its own PR into `milestone/1.9.0` before this branch starts**. Its scope is **P4 Tasks 1, 2, 3, 8a, 11a, 12a, 18, 19, 20** (Task 18 needs the image core, cache and route of Tasks 2 and 3 and carries ADR 0078 and the Task 20 fake's loopback image server). If it is not merged yet, stack on `feat/1.9.0-p4` at the Task 20 commit and rebase. Interfaces consumed from P4, as that plan fixes them: `capabilities.py` (`CAPABILITIES["kept"]`), `app/integrations/kept/codes.py: fold_short_code(value: str) -> str | None`, `app/integrations/kept/plugin.py: KeptPlugin(StoreBoundPlugin)` (`is_configured()` is an **instance** method; the plugin comes from the integration registry, never from the class), `app/integrations/kept/lines.py: clean_name_line(name: str) -> str`, `container_lines(name, brand, model, code) -> tuple[str, str, str]`, `place_lines(name, path, code)`, `thing_lines(name, brand_model, place_path, code)`, `line_map(kind: Literal["container","place","thing"]) -> LineMap`; settings `integrations.kept.url`, `.web_url`, `.token`, `.timeout`, `integrations.kept.label.<kind>.{content_type,layout_preset,orientation,copies}` and `LookupResult.extra["label_defaults"]`; `KeptPlugin.lookup` returns a `LabelData` (it has `source_app`); `app/integrations/details.py: build_fields`; the frontend `useLookupApps`, the `/info`-driven test helper of 11a, `kept` in `INTEGRATION_APPS` and the connection tab (Task 20). **First read step of Task 3:** open the merged P4 files and confirm the parameter types of `place_lines` and `thing_lines` (P4 passes `brand_model` combined; the P5a builder takes `brand` and `model` separately and joins them with P4's own cleaning).

## Global Constraints

- Branch `feat/1.9.0-p5a` off `milestone/1.9.0` (after the P4 Kept PR); PR targets `milestone/1.9.0`. The spec and plan stay on `docs/1.9.0-p5a-kept-webhook` (PR #544) until it merges.
- Decision labels: ADRs, register rows and code comments cite only the public register labels (D76 onward for P5a). The milestone-design labels D1, D2, D21 mean other decisions in the register; write "milestone decision D2" where needed. **A code comment cites a label only in a commit whose register row already exists** (`test_every_code_label_is_registered` scans `backend/app` and `frontend/src`): Tasks 3 and 4 cite none.
- ADR numbers: P3 took 0074 to 0076, P4 takes 0077 to 0084 (D68 to D75); P5a uses **0085 / D76** to **0088 / D79**, free on 2026-12-15 (re-check `docs/decisions/`, the README index and open PRs before each). File order, no gap: 0085 signature authentication (Task 5), 0086 accepted once (Task 6), 0087 Kept rule source and 0088 QR address, both in Task 8 (0088 documents the rule built in Task 3). The owner side (this builder, on the owner's decision) writes each ADR inside its task, from `docs/decisions/_template.md`, English, one decision, about one screen, only `Supersedes`/`Related` relations (never name 0017: it is superseded by 0049), plus the README index row and `register.md` row; guards: `backend/tests/unit/test_adr_index.py`, `test_decision_register.py`.
- Every review finding (Critical, Important AND Minor) is fixed in the fix round of its task, never parked; no collect or triage issues.
- Checkboxes of #489 are ticked as soon as an item is done and must be 0 open before closing: `gh issue view 489 --repo strausmann/labelyard --json body -q '[.body|scan("- \\[ \\]")]|length'`.
- Locally only lint, format, type check, the changed or new test files and counter-tests run; the full suite runs in CI (Vitest/Playwright likewise: changed files). New route and service code must carry its own tests so CI's patch coverage (Codecov) stays green; no whitelist entries.
- Every new file starts with the SPDX header of its neighbours (`# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors` / `# SPDX-License-Identifier: AGPL-3.0-or-later`, or the HTML-comment form in docs); the licence policy tests fail without it.
- English prose in every repo artifact. Website pages in en and de; app strings get de and en entries (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`).
- Commit author `projects@strausmann.ch`; no Claude trailers; Conventional Commits with `(1.9.0 P5a, #489)`; explicit paths, never `git add -A`; read `git status --short` before every commit; never add files under `.superpowers`.
- No real data anywhere: hosts `*.example.invalid`, the canary name `Zed Canary`, the invented test body of spec 8 (host `kept.example.invalid`). Run `sh docs/designs/1.9.0/src/leakcheck.sh` on docs.
- Values copied from the spec, verbatim: body cap **64 KiB**; signature header at most **200 bytes**, form `t=<digits>,v1=<64 lowercase hex>`; timestamp window **300 s** both ways; previous secret valid **60 minutes**; secret **32 to 256 printable ASCII characters, no spaces**; delivery id **1 to 128 printable ASCII**; hub cap **120 deliveries per minute** (`429` with `Retry-After`); answer within **5 s**; copies **1 to 10 accepted, above 10 `422 kept_copies_too_many`**; status codes and code names of spec 6.1 (a duplicate is `200`, not `202`).
- No new Alembic revision (head `20261213i4`). The once-only rows reuse `inbox_idempotency` under its check constraint (`outcome` in `parked`, `merged`, `printed`) by the mapping of spec 6.3. If a task finds the schema cannot hold something, stop and amend the plan.
- After every API change regenerate `frontend/src/api/schema.gen.ts` **and** `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`) and commit both with the task.
- Every mutation (idempotency row, settings write, line, job) is tested with happy, refusal and storage-error cases; the receiver makes no outbound call. Each regression test is run once against the unfixed code (counter-test), the result noted in the commit body, and the counter-test must show **which layer fired** (distinct error code or reason).
- Fixed error texts (ADR 0068): no secret, signature, delivery id, body field, printer name or address in any answer, application log line or exception text. Logs carry type names, line ids and outcomes only (`app/inbox/safe_log.py`, `log_value`).
- Test fixtures: the reusable `hub`/`Rig` fixtures live in `backend/tests/integration/test_grocy_label_webhook.py` and `test_grocy_sheet_label.py` (module-level, not a conftest); Task 7 moves what it needs into `backend/tests/helpers/kept_rig.py` and imports it from both Grocy files without changing their tests. `backend/tests/integration/api/` has its own conftest. New test directories get `__init__.py`.
- UI tasks load `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native` first; the abnahme check is `impeccable:impeccable`; every field is checked with the on-screen keyboard open on a 390 px short viewport. Reference shots at `390x500` exist only for P5a-3a and P5a-3b; for the tab and the dialog the Playwright test drives a 390 x 500 viewport itself and asserts the field and the primary button are inside it (no reference image).
- Hardware results go into `docs/learnings/print-feasibility.md` from the operator's report; the builder asks for the print and never fakes it.
- The 6-phase security audit is not part of this package's merges; it runs once at the 1.9.0 release (operator rule), with the receiver on its list (spec 10). The release candidate the operator tests therefore carries a public signature-authenticated endpoint before that audit; Task 16 says so in the recipe.

## Review Focus

1. A body that is valid JSON but whose signature covers different bytes (re-serialised, extra whitespace, key order) and a header with two `v1=` values: only exact raw bytes verify (Task 5, Task 7).
2. The same print sent twice: same delivery id with a fresh body (Kept regenerates `sent_at`), a captured signed message with a fresh delivery id, two racing identical deliveries, a crash between job creation and finalisation followed by Kept's **Try again**, and a mixed delivery whose print-now half failed: one print each, and only the missing half re-runs (Tasks 6 and 8).
3. `test` in the body versus the `Kept-Test` header, and a test delivery whose `label_url` is malformed (Task 7).
4. Hostile text: a name with control characters or 10 000 characters, a `label_url` that is `/l/` of another code, carries user info, or points elsewhere, `kind` unknown, `copies` 0, 11, 99 (Task 3).
5. A burst of 30 deliveries, the 121st in a minute, a full inbox, a print-now to a disabled printer, a Kept URL change after the secret was saved (Tasks 4, 8, 9). On a phone: clipboard refused over plain http and a failed secret save must never show a secret that was not saved (Task 12).

---

### Task 1: Extract the source-neutral executor from the Grocy route

**Files:**
- Create: `backend/app/inbox/execute.py`
- Modify: `backend/app/inbox/grocy_execute.py` (keeps `_park`, `_accept`, `_unpark`, `_Added`, `_versioned`, `record_failed`, `process_label`, `require_enabled`, `body_hash_of` and the Grocy error texts; imports and re-exports the moved names), `backend/app/sheets/grocy_sheet.py` (`GrocySheetLabels.accept` and `record_failed` gain `source: str = "grocy"`, stored in the job payload and used for the sheet's recorded source and purpose; `is_deferred_sheet` is already source-agnostic and stays), `backend/app/api/routes/jobs.py` (`_retry_deferred_sheet` answers a fixed `job-not-retryable` for a payload whose source is not `grocy` instead of failing on the Grocycode)
- Test: `backend/tests/unit/inbox/test_execute.py`, `backend/tests/integration/test_jobs_retry_deferred_sheet_kept.py`; unchanged Grocy suites as the counter: `backend/tests/unit/inbox/test_grocy_execute.py`, `test_failure_logging.py`, `backend/tests/integration/test_grocy_label_webhook.py`, `test_grocy_label_rules.py`, `test_grocy_sheet_label.py`, `test_webhook_call_replay.py`

**Interfaces:**
- Produces (`execute.py`): the dataclasses `TapeTarget(service)`, `PageTarget(printer, sheet_type)`, `PreparedDecision(decision, rule_id, target=None, intended_printer_id=None)` and `ExecutionResult(outcome, item_ids, job_ids)` moved unchanged; `@dataclass(frozen=True) class RefusalTexts: printer_code: str; printer_text: str; sheet_code: str; sheet_text: str`; `async def prepare(request, session, auth: AuthContext, decisions: list[ResolvedDecision], *, rule_id: UUID | None, texts: RefusalTexts) -> list[PreparedDecision]` (the former `prepare` and `_print_target`, the 503 codes now from `texts`); `def combine(*, printed: bool, parked: bool, duplicate: bool) -> Outcome`; `def choose(rule_set, properties)`, `def decide(rule_set, properties)` unchanged; `Outcome = Literal["printed","parked","mixed","skipped","duplicate","rejected"]`. `grocy_execute` passes `RefusalTexts("grocy_label_printer_unavailable", <today's text>, "grocy_label_sheet_type_unavailable", <today's text>)` byte for byte. Grocy tests patch `grocy_execute._accept` and import `_Added`, `_unpark` (test_grocy_label_rules.py, test_failure_logging.py): those stay where they are.

- [ ] **Step 1: Write the failing tests** in `test_execute.py`: `test_prepare_uses_the_refusal_texts_it_is_given` (a fake `RefusalTexts` yields its own codes and texts for an unknown printer and for a page printer without a sheet type), `test_prepare_checks_every_print_now_before_returning`, `test_unknown_printer_refused_before_the_access_check`, `test_combine_table`, `test_choose_skips_a_rule_the_engine_cannot_evaluate`, `test_grocy_refusal_texts_are_pinned` (the exact Grocy codes and sentences); `test_jobs_retry_deferred_sheet_kept.py`: `test_a_failed_kept_sheet_job_is_not_retryable_with_a_fixed_error` (no 500), `test_a_failed_grocy_sheet_job_still_retries`.
- [ ] **Step 2: Run** `pytest backend/tests/unit/inbox/test_execute.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Move** the generic parts per the Interfaces; edit nothing else.
- [ ] **Step 4: Run** the new files and the six unchanged Grocy suites. Expected: PASS with zero edits to the Grocy files. Counter-test: change the Grocy `printer_code` passed by `grocy_execute`; the pinned test and the unchanged Grocy integration test for that 503 both fail (the text alone is only pinned in `test_execute.py`, the code is asserted by Grocy's suites).
- [ ] **Step 5:** `ruff check`, `ruff format --check`, `mypy` on the touched files; commit `refactor(inbox): source-neutral decision executor (1.9.0 P5a, #489)`.

---

### Task 2: Print options through the deferred tape path

**Files:**
- Modify: `backend/app/services/print_service.py` (`accept_deferred_job(..., options: PrintOptions | None = None)`; the options' `orientation` and `layout_preset` are stored in the job payload and used by `_complete_deferred` instead of `PrintOptions()`), `backend/app/services/ql_layout.py` only if a fallback helper is needed
- Test: `backend/tests/unit/services/test_print_service_deferred_options.py`

**Interfaces:**
- Consumes: `PrintOptions` (`app/schemas/print_request.py`), `_resolve_layout(tape_mm, options)` / `resolve_layout` (ql_layout.py), `UnsupportedTapeError`.
- Produces: `accept_deferred_job(raw, *, content_type, source_app, api_key_id, source_ip, retry_of=None, options: PrintOptions | None = None) -> UUID`. `None` keeps today's behaviour exactly. Premise corrected: `_complete_deferred` already resolves a 62/102 mm roll to across and compact through `_resolve_layout(tape_mm, PrintOptions())` (plus the printer's stored defaults); the gap is only the **per-kind Kept settings that differ from the tape default** (an admin sets `along` or another preset for a kind). A requested orientation the tape cannot do (across on a PT tape) **falls back to the resolved default in the deferred path** and never fails the job; explicit API requests keep raising `UnsupportedTapeError`.

- [ ] **Step 1: Write the failing tests** with values that differ from the default: `test_options_none_keeps_todays_resolution` (62 mm, no options: across and compact, as today), `test_options_along_on_62mm_reach_the_resolved_layout` (red on unfixed code), `test_options_non_default_preset_reach_the_layout`, `test_options_survive_a_restart_recovery` (the stored payload carries them), `test_across_on_a_pt_tape_falls_back_in_the_deferred_path`, `test_explicit_api_request_across_on_pt_still_raises` (the non-deferred path is unchanged).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the keyword, the payload keys and the fallback. **Step 4: Run** the file and the existing deferred-job tests. PASS. Counter-test: store the options but resolve with `PrintOptions()`; `test_options_along_on_62mm_reach_the_resolved_layout` fails.
- [ ] **Step 5:** commit `feat(print): deferred jobs carry print options (1.9.0 P5a, #489)`.

---

### Task 3: Kept payload schema, label builder and QR address

**Files:**
- Create: `backend/app/schemas/kept_label.py`, `backend/app/integrations/kept/label.py`, `backend/tests/fixtures/kept_label_test_delivery.json` (the invented body of spec 8)
- Modify: `backend/app/integrations/kept/plugin.py` (`lookup` builds its label through `build_kept_label` and wraps it)
- Test: `backend/tests/unit/integrations/test_kept_label_payload.py`, `backend/tests/unit/integrations/test_kept_label_builder.py`

**Interfaces:**
- Consumes: `fold_short_code`, `container_lines`, `place_lines`, `thing_lines`, `line_map`, `clean_name_line`, `integrations.kept.web_url`, `to_snapshot`, `RawLabelData` (`extra="forbid"`, no `source_app`), `LabelData`.
- Produces (`kept_label.py`): `class KeptLabelPayload(BaseModel)` (`extra="ignore"`) with the bounded fields of spec 8.1; `KeptLabelAccepted(outcome: Literal["printed","parked","mixed","skipped","duplicate","test"], item_ids: list[UUID], job_ids: list[UUID])`; `class KeptCopiesError(ValueError)`; `def copies_for_line(payload) -> int` (1 to 10, else `KeptCopiesError`).
- Produces (`label.py`): `qr_address(web_url: str, label_url: str, code: str) -> str` (spec 8.3; raises `KeptLabelRejected`, fixed code `kept_label_invalid`); `place_path_of(path: list[str]) -> list[str]` (drops the location name, B12); `build_kept_label(kind, *, name, brand, model, place_path: list[str], code: str, qr_url: str, content_type: ContentType) -> RawLabelData` (joins brand and model for P4's `brand_model`); `label_from_payload(payload, *, web_url: str, content_type: ContentType) -> RawLabelData`; `properties_of(payload) -> dict[str, Any]` (spec 8.5). `KeptPlugin.lookup` converts explicitly: `LabelData(source_app="kept", **raw.model_dump())` where `RawLabelData` and `LabelData` share the field names `title`, `primary_id`, `qr_payload`, `secondary`, `items`, `swatch`; a test pins that no field is lost.

- [ ] **Step 1: Write the failing tests.** Payload: `test_real_test_delivery_validates` (fixture: `kind` thing, `test` true, `details.container` ignored), `test_unknown_fields_ignored_and_not_kept`, `test_event_other_than_label_print_refused`, `test_kind_unknown_refused`, `test_copies_bounds` (0 refused; 1 and 10 accepted by `copies_for_line`; 11 and 99 raise `KeptCopiesError`), `test_name_control_characters_removed_and_bounded`, `test_params_bounds_and_names`, `test_short_code_folds_hyphen_and_case_or_refuses`. Builder: `test_qr_with_web_url_ignores_the_payload_address`, `test_qr_without_web_url_accepts_only_the_exact_shape` (table: other code, `http` and `https` accepted, user info, query, fragment, no host, path `/l/K7D2QX/`, `javascript:`, 600 characters: all refused except the two shapes), `test_container_place_thing_labels_equal_the_plugin_label` (the same inputs through `lookup` and through `label_from_payload` give equal fields, table from the #173 examples), `test_lookup_conversion_keeps_every_field`, `test_place_path_drops_the_location_name`, `test_fewer_lines_for_smaller_content_types`, `test_properties_table` (the fixture gives `kind=thing`, `type="Power tool"`, `tags="tools"`, `copies=1`, `location="Home"`, `params` absent for `{}`), `test_snapshot_never_holds_serial_condition_lifecycle_or_purchase`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement**; `plugin.lookup` delegates to `build_kept_label` so one implementation serves both feeders.
- [ ] **Step 4: Run** the new files plus P4's `test_kept_label.py` and `test_kept_lines.py` unchanged. PASS. Counter-test: have `label_from_payload` build lines with its own copy of the cleaning; the equality test fails.
- [ ] **Step 5:** commit `feat(kept): payload schema, label builder and QR address (1.9.0 P5a, #489)`.

---

### Task 4: Webhook settings, secret lifecycle service and admin API

**Files:**
- Create: `backend/app/integrations/kept/webhook_secret.py`, `backend/app/api/routes/kept_webhook_admin.py`
- Modify: `backend/app/settings_store/registry.py` (four keys **outside** the integration prefix: `webhooks.kept_label.enabled` bool default false, `.secret` secret, `.secret_previous` secret, `.secret_previous_until` int epoch seconds, no `env_field`; `MANAGED_KEYS` frozenset of the four), `backend/app/settings_store/store.py` (the generic write path refuses `MANAGED_KEYS`; `describe()` omits them), `backend/app/api/routes/settings_api.py` (maps the refusal to `422 setting_managed`), `backend/app/services/cleanup_task.py`, `backend/app/main.py`
- Test: `backend/tests/unit/integrations/test_kept_webhook_secret.py`, `backend/tests/integration/api/test_kept_webhook_admin.py`

**Interfaces:**
- Produces (`webhook_secret.py`): `class KeptWebhookSecrets(store, clock)`: `candidates() -> list[bytes]` (current, then previous while `now < secret_previous_until`; empty when none); `async rotate(session, secret: str) -> Rotation` (32 to 256 printable ASCII without spaces else `KeptSecretInvalidError`; a first secret has no previous; otherwise the current moves to the previous slot with `until = now + 3600`, in one transaction); `async remove(session)` (removes both, `enabled` false); `async drop_previous(session)`; `fingerprint() -> str | None` (first 8 hex of `SHA-256("labelyard-kept-webhook:" + secret)`); `previous_valid_until() -> int | None`; `@dataclass(frozen=True) Rotation(fingerprint: str, previous_valid_until: int | None)`.
- Produces (admin API, scope `admin`, spec 9.2): `GET /api/v1/integrations/kept/label-webhook` -> `{enabled, url, secret_set, fingerprint, previous_valid_until, last_call}` (`url` is `<public_url>/api/v1/webhook/kept/label` or `null` when `general.public_url` is empty; `last_call`: time, outcome, reason of the newest `webhook_calls` row of route `kept/label`); `PUT .../label-webhook` `{enabled}` (`422 secret_required` when enabling without a secret); `PUT .../label-webhook/secret` `{secret}` -> `{fingerprint, previous_valid_until}`, never the secret; `DELETE .../secret`; `DELETE .../secret/previous`. Codes: `secret_invalid` (422), `secret_required` (422).

- [ ] **Step 1: Write the failing tests:** unit: `test_first_secret_has_no_previous`, `test_rotation_moves_current_to_previous_for_60_minutes`, `test_previous_not_a_candidate_after_expiry` (clock +3601 s), `test_drop_previous_removes_it_at_once`, `test_secret_length_and_characters` (31, 32, 256, 257 characters; a space; non-ASCII; leading space), `test_fingerprint_changes_on_rotation_and_reveals_nothing`, `test_remove_disables_the_webhook`. Store: `test_secret_saves_with_no_kept_url_configured`, `test_changing_the_kept_url_keeps_the_webhook_secret_verifying` (set the secret, change `integrations.kept.url` and its token, `candidates()` still holds the secret), `test_webhook_keys_are_not_in_integration_secret_keys` (`integration_secret_keys("kept")` has none of them), `test_generic_settings_route_refuses_the_managed_keys` (`PUT /api/v1/settings` gives `422 setting_managed`; `GET` lists none), `test_secret_saved_sealed_at_rest` (the raw row is not the plaintext). API: `test_put_secret_answers_fingerprint_only` (the secret appears nowhere in the response, `caplog` or a following `GET`), `test_enable_without_secret_422`, `test_url_is_null_without_a_public_url`, `test_admin_scope_required_for_every_route` (`print` and `inbox` keys refused), `test_last_call_has_no_payload_fields`, `test_cleanup_drops_an_expired_previous_secret`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: register the secret as `integrations.kept.label_webhook.secret`; `test_changing_the_kept_url_keeps_the_webhook_secret_verifying` and `test_secret_saves_with_no_kept_url_configured` fail; let `candidates()` ignore the expiry; the expiry test fails; echo the secret from `PUT`; the no-secret test fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): label webhook settings and secret rotation (1.9.0 P5a, #489)`.

---

### Task 5: Signature verification and ADR 0085

**Files:**
- Create: `backend/app/integrations/kept/signature.py`, `backend/tests/helpers/kept_sender.py`, `docs/decisions/0085-the-kept-label-webhook-is-authenticated-by-its-signature-alone.md`
- Modify: `docs/decisions/README.md`, `register.md` (D76)
- Test: `backend/tests/unit/integrations/test_kept_signature.py`

**Interfaces:**
- Produces (`signature.py`): `class SignatureRefused(Exception)` with `reason: Literal["signature_missing","signature_malformed","signature_mismatch","timestamp_stale","secret_not_set"]` (to the call log, never into the answer); `@dataclass(frozen=True) class VerifiedSignature: timestamp: int; digest: str` (SHA-256 hex of the whole header value); `def verify(header: str | None, raw_body: bytes, secrets: Sequence[bytes], *, now: int) -> VerifiedSignature` implementing spec 6.2: at most 200 bytes, `t=<digits>,v1=<64 lowercase hex>` (further `v1=` values tried, other parameters ignored), `|now - t| <= 300`, `hmac.compare_digest` on bytes over `b"<t>." + raw_body`, every candidate tried.
- Produces (`tests/helpers/kept_sender.py`): `sign(body: bytes, secret: str, *, t: int) -> str`, `kept_headers(body, secret, *, t, delivery, test=False) -> dict[str, str]` (`Content-Type`, `Kept-Event: label.print`, `Kept-Delivery`, `Kept-Signature`, `Kept-Test: true` only when `test`), `delivery_body(kind="thing", **overrides) -> bytes` from Task 3's fixture.

- [ ] **Step 1: Write the failing tests:** `test_valid_signature_verifies`, `test_one_flipped_body_byte_refused`, `test_resigned_whitespace_variant_refused`, `test_missing_header_reason_signature_missing`, `test_malformed_table` (`t=` only, uppercase hex, 63 and 65 hex characters, non-digit `t`, 201 bytes, empty `v1`: all `signature_malformed`), `test_wrong_secret_reason_mismatch`, `test_no_secret_reason_secret_not_set`, `test_timestamp_window` (now minus 300 and plus 300 accepted; 301 each way `timestamp_stale`), `test_second_v1_value_is_tried`, `test_previous_secret_candidate_verifies`, `test_stale_and_mismatch_have_different_reasons`, `test_compare_is_constant_time` (static guard: `hmac.compare_digest` imported, no `==` on digest strings).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** `verify`; compute the HMAC for every well-formed header so mismatch and stale cost the same.
- [ ] **Step 4: Run.** PASS. Counter-tests: verify over `json.dumps(json.loads(body))` instead of the raw bytes: `test_resigned_whitespace_variant_refused` fails; widen the window to 600: the 301 s case fails.
- [ ] **Step 5: ADR 0085 / D76** (one decision: the Kept label webhook authenticates by `Kept-Signature` alone, over the raw bytes, 300 s window, constant-time compare; the secret is chosen in the browser, sealed, never returned, rotated with a 60-minute overlap, kept outside the Kept URL binding; the receiver acts as the fixed `kept-webhook` principal bounded by admin rules; `Related: 0049, 0059, 0073, 0076`; settles milestone decision D2). Index row, register row. Commit `feat(kept): signature verification (1.9.0 P5a, #489)`.

---

### Task 6: Accepted once (reserve first), and ADR 0086

**Files:**
- Create: `backend/app/integrations/kept/once.py`, `docs/decisions/0086-a-signed-kept-delivery-is-accepted-once.md`
- Modify: `backend/app/inbox/idempotency.py` (`remember(..., settled: bool = False)`; new `async def finalize(session, scope, *, item_id, outcome, job_ids)` and `async def release(session, scopes: Sequence[str]) -> None`; existing callers untouched), `docs/decisions/README.md`, `register.md` (D77)
- Test: `backend/tests/unit/integrations/test_kept_once.py`, `backend/tests/integration/test_kept_once_database.py`

**Interfaces:**
- Consumes: `idempotency.lookup`, `remember`, `purge`, the model constraint `INBOX_OUTCOMES = ("parked","merged","printed")` (`String(8)`).
- Produces (`once.py`): `delivery_scope(id) -> str` (`"kept-webhook:" + id`), `half_scope(id, half: Literal["park","print"]) -> str` (`delivery_scope(id) + ":" + half`), `signature_scope(digest) -> str`; `delivery_id_valid(value) -> bool`; `stored_outcome(outcome: Literal["printed","parked","mixed","skipped","test"], *, all_merged: bool = False) -> Literal["parked","merged","printed"]` (spec 6.3 mapping); `encode_ids(item_ids, job_ids) -> list[str]` and `decode_ids(job_ids) -> tuple[list[UUID], list[UUID]]` (`i:<id>`, `j:<id>`); `@dataclass class Reservation` (which halves are final, which are free); `async def reserve(session, *, delivery_id, digest, halves: Collection[str]) -> ReserveResult` where `ReserveResult` is one of `Fresh(reservation)`, `Resume(reservation, final_halves)` (delivery row exists, some halves free), `Duplicate(item_ids, job_ids)` (delivery final, or the signed-message row exists, or a half is reserved but not final: the crash case); `async def finalize_half(session, reservation, half, *, item_ids, job_ids)`; `async def finalize_delivery(session, reservation, *, outcome, all_merged=False)`; `async def release_failed(session, reservation, half)` (the half row, the signed-message row and, when no half is final, the delivery row); `async def record_test(session, *, digest)` (the signed-message row only). **Every Kept row is inserted with `settled_at` set** so the existing purge removes it after `inbox.idempotency_days`. The delivery row stores a fixed `request_hash` so the id alone is the key and no `IdempotencyConflictError` is possible.

- [ ] **Step 1: Write the failing tests** (database-backed ones in `test_kept_once_database.py` against the real constraint): `test_every_outcome_the_route_can_produce_is_storable` (printed, parked, mixed, skipped, test each go through `stored_outcome` and write; the raw values `mixed`, `skipped`, `test`, `duplicate` would violate the check), `test_all_merged_park_stores_merged`, `test_same_delivery_id_with_another_body_is_a_duplicate_not_a_conflict`, `test_same_signed_message_with_a_fresh_delivery_id_is_a_duplicate`, `test_reserve_is_arbitrated_by_the_unique_scope_key` (two concurrent `reserve` calls: one `Fresh`, one `Duplicate`), `test_known_failure_releases_only_the_failed_half`, `test_mixed_delivery_resumes_the_missing_half` (park half final, print half released: the next `reserve` is `Resume` with the park half final), `test_crash_leaves_the_half_reserved_and_the_retry_is_a_duplicate`, `test_multi_line_park_returns_all_ids` (four lines and two jobs round-trip through `encode_ids`/`decode_ids`), `test_all_kept_rows_are_purged_after_the_retention` (print-only, skipped and test rows have no item; the existing `purge` deletes them after 7 days and not before), `test_delivery_id_validity_table` (0, 1, 128, 129 characters; control character; non-ASCII; `None`), `test_record_test_writes_only_the_signed_message_row`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: store the answer's outcome unmapped: `test_every_outcome_the_route_can_produce_is_storable` fails on the check constraint; compare the body hash: the other-body test fails; leave `settled_at` null: the purge test fails; do not release on failure: `test_known_failure_releases_only_the_failed_half` fails.
- [ ] **Step 5: ADR 0086 / D77** (one decision: a signed delivery is accepted once; reserve first, halves tracked, a known failure releases, a crash keeps the reservation; keyed on the delivery id alone plus the signed message; `Related: 0074, 0075, 0085`). Index row, register row. Commit `feat(kept): a signed delivery is accepted once (1.9.0 P5a, #489)`.

---

### Task 7: The route, part one: gates, test deliveries, guardrail, call log

**Files:**
- Create: `backend/app/api/dependencies/kept_signature.py`, `backend/app/api/routes/kept_label.py`, `backend/tests/helpers/kept_rig.py` (the fake-printer and app fixtures the Grocy suites define at module level, moved here and imported back by `test_grocy_label_webhook.py` and `test_grocy_sheet_label.py` without changing their tests)
- Modify: `backend/app/auth/dependencies.py` (`AuthContext.source` gains `"kept-webhook"`; `kept_webhook_context(ip: str) -> AuthContext` with scope `print`, no key id, no printer restriction), `backend/app/api/webhook_call_log.py` (`RECORDED_PATHS["/api/v1/webhook/kept/label"] = _Route("kept/label", "kept", "app.schemas.kept_label:KeptLabelPayload")`, no stored query; **no header storage is added**), `backend/app/main.py`, `backend/tests/unit/api/test_route_auth_coverage_guardrail.py` (`"require_kept_signature"` joins `_RECOGNISED_AUTH_MARKERS`)
- Test: `backend/tests/integration/api/test_kept_label_webhook_gates.py`

**Interfaces:**
- Consumes: Tasks 3 to 6, `read_bounded`, `publish_auth`, `record_call`.
- Produces: `async def require_kept_signature(request: Request) -> VerifiedDelivery` (spec 6.1 steps 1 to 5 in order: switch off `503 kept_label_disabled`; not JSON `415 json_required`; bounded 64 KiB `413 body_too_large`; signature, every refusal `401 invalid_signature` with the finer reason passed to `record_call(reason=...)`; then `publish_auth(request, "kept-webhook", None)`); `@dataclass(frozen=True) class VerifiedDelivery: raw: bytes; body_hash: str; digest: str`; the route `POST /api/v1/webhook/kept/label` returning `KeptLabelAccepted`, documenting the spec 6.1 status table in OpenAPI. This task implements steps 6 to 9: `400 delivery_id_invalid`; **duplicate answers** (`reserve` says `Duplicate`: `200 {"outcome":"duplicate", item_ids, job_ids}`; this task reads pre-seeded rows, Task 8 writes real ones); parse and validate (`422 kept_label_invalid`, `422 kept_copies_too_many`, and the `qr_address` shape check **before** the test branch); test deliveries (`200 {"outcome":"test"}` after `record_test`). A non-test delivery that passes every gate answers `501 not_implemented` from a temporary guard that Task 8 removes (the only temporary code).

- [ ] **Step 1: Write the failing tests** with the Task 5 sender: `test_disabled_answers_503_before_anything_else`, `test_non_json_415_before_signature`, `test_body_over_64_kib_413`, `test_every_signature_failure_is_one_401_text` (missing, malformed, wrong secret, stale, no secret: identical status, body and headers), `test_signature_failure_reason_in_the_call_log` (five distinct reasons), `test_valid_signature_marks_the_call_authenticated` (authenticated bucket; an unauthenticated flood does not evict it), `test_delivery_id_missing_or_invalid_400`, `test_duplicate_answers_200_with_the_first_ids` (seeded rows), `test_payload_invalid_and_copies_refused_with_fixed_texts`, `test_test_delivery_answers_200_and_stores_nothing` (no line, no job, no delivery row, one call-log row with outcome `test`, one signed-message row), `test_body_decides_not_the_header` (body `false` with `Kept-Test: true` is a real delivery; body `true` without the header is a test), `test_test_delivery_with_a_malformed_label_url_is_422`, `test_test_delivery_with_a_bad_signature_401`, `test_route_is_registered_as_signature_authenticated` (the guardrail recognises `require_kept_signature`; the route is not in `_PUBLIC_BY_DESIGN`), `test_authorization_header_is_ignored_and_a_refused_call_with_it_is_counted_not_recorded` (the documented pitfall).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** The dependency reads the body once and hands the raw bytes on.
- [ ] **Step 4: Run** the file, the guardrail test and the two Grocy suites that import `kept_rig`. PASS. Counter-tests: move the switch check after the signature: `test_disabled_answers_503_before_anything_else` fails; trust `Kept-Test`: `test_body_decides_not_the_header` fails; drop `publish_auth`: `test_valid_signature_marks_the_call_authenticated` fails; run the QR check after the test branch: the malformed-URL test fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): label webhook gates and test deliveries (1.9.0 P5a, #489)`.

---

### Task 8: The Kept rule source, execution, ADR 0087 and ADR 0088

**Files:**
- Create: `backend/app/inbox/kept_execute.py`, `docs/decisions/0087-kept-deliveries-are-routed-by-a-kept-rule-source.md`, `docs/decisions/0088-the-kept-qr-address-is-computed-by-the-server.md`
- Modify: `backend/app/inbox/sources.py` (`RULE_SOURCES["kept"]`; `RuleSource` gains `copies_from_source: bool = False` and `preview: Callable[[Any], RawLabelData | None] | None = None`), `backend/app/inbox/rule_admin.py` / `rules.py` to expose `copies_from_source` in the `GET /print-rules` view, `backend/app/api/routes/kept_label.py` (removes the Task 7 guard), `docs/decisions/README.md`, `register.md` (D78, D79)
- Test: `backend/tests/unit/inbox/test_kept_rule_source.py`, `backend/tests/integration/api/test_kept_label_webhook_routing.py`

**Interfaces:**
- Consumes: Task 1 (`prepare`, `combine`, `choose`, `decide`, `RefusalTexts`), Task 2 (`options`), Task 3, Task 6 (`reserve`, `finalize_half`, `finalize_delivery`, `release_failed`), P3 `add_label_line`/`NewLabelLine`, `to_snapshot`, `InboxLimits`, `write_transaction`, `inbox_summary`/`publish_changed`, `GrocySheetLabels.accept(..., source="kept")`.
- Produces: `RULE_SOURCES["kept"]` with `display_name="Kept"`, the seven properties of spec 8.5, `content_types=("qr_three_lines","qr_two_lines","qr_one_line","qr_only")` (the first is the preset default), `copies_from_source=True`, no presets, a tolerant `extract_properties`; `async def process_delivery(request, session, verified, payload, *, on_rule) -> DeliveryResult(outcome, item_ids, job_ids)` implementing the **reimplemented Kept path** (Grocy's `_park`, `_unpark` and `_accept` stay Grocy's): per delivery under a per-delivery `asyncio.Lock` held in `app.state` (entries removed when idle); `reserve` first; `prepare` all print-now decisions (a refusal releases and answers 503/403 with nothing stored); one **label per decision** built by `label_from_payload` with that decision's content type; the **park half** in one write transaction (all lines via `add_label_line`, `refreshable = registry plugin instance .is_configured()`, `item_ref` the folded code, `copies = copies_for_line(payload)`, `origin="webhook"`, `origin_detail="kept"`), `inbox_full` leaves nothing; `finalize_half`; the **print half**: for each print-now decision `copies` deferred jobs on a tape/roll printer (`accept_deferred_job(options=<per-kind defaults>)`), or `copies` cells on a page printer (`GrocySheetLabels.accept` once per copy), `finalize_half`; a failure after the park half undoes **nothing** that is final (the retry skips it) and releases the failed half; `finalize_delivery`; then publish the inbox event. The principal is `kept_webhook_context`. Refusal texts `kept_label_printer_unavailable`, `kept_label_sheet_type_unavailable`.

- [ ] **Step 1: Write the failing tests.** Source: `test_properties_of_each_kind`, `test_missing_property_never_matches`, `test_kept_source_offers_four_content_types_and_no_presets`, `test_copies_from_source_flag_in_the_print_rules_view`. Routing (fake printers from `kept_rig`: a QL roll, a PT tape, a sheet printer with a sheet type): `test_thing_to_a_roll_place_to_a_tape_container_to_a_sheet`, `test_no_matching_rule_parks_by_the_preset_default`, `test_skip_answers_202_skipped_and_is_remembered`, `test_mixed_decisions_park_one_and_print_one`, `test_copies_come_from_kept_not_from_the_decision` (decision 3, delivery 2: 2), `test_copies_n_means_n_jobs_on_a_roll_and_n_cells_on_a_sheet`, `test_copies_above_10_refused_and_nothing_stored`, `test_two_identical_container_deliveries_merge_into_one_line_with_added_copies` (clamped at 10), `test_parked_container_labels_fill_one_sheet_from_the_cart`, `test_print_now_container_on_a_roll_uses_the_kept_options` (a per-kind `along` setting reaches the job payload), `test_each_decision_builds_its_own_label` (two decisions with different content types), `test_refreshable_follows_the_kept_connection` (true with the plugin instance configured, false without), `test_unprintable_target_503_stores_nothing_and_remembers_nothing` (disabled printer; page printer without a sheet type), `test_full_inbox_409_stores_nothing`, `test_nested_contents_route_per_kind`, `test_snapshot_has_no_serial_or_purchase`. Once-only with effects: `test_same_delivery_id_with_a_fresh_body_prints_once` (200 duplicate on the second), `test_a_captured_signed_message_with_a_fresh_delivery_id_prints_once`, `test_two_racing_identical_deliveries_produce_one_effect` (concurrent; one line or one job set), `test_retry_after_a_503_is_processed_afresh`, `test_crash_between_job_creation_and_finalisation_then_try_again_does_not_print_twice` (kill the process path after `accept_deferred_job`, before `finalize_half`; the next delivery with the same id answers duplicate and no second job exists), `test_mixed_delivery_with_a_failed_print_half_retries_only_the_print_half` (park final, print refused by a storage error on the first try; the retry prints and parks nothing again), `test_park_half_is_atomic` (a failure between two lines of one delivery leaves none), `test_multi_line_delivery_duplicate_returns_all_ids`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.**
- [ ] **Step 4: Run.** PASS. Counter-tests: take the decision's copies: `test_copies_come_from_kept_not_from_the_decision` fails; reserve after the effect: the racing test fails; finalise before the effect: the crash test fails; release the park half on a print failure: the mixed-retry test fails; skip the options: the options test fails.
- [ ] **Step 5: ADR 0087 / D78** (one decision: Kept deliveries are routed by the Kept rule source of spec 8.5; label data from the payload through the plugin's pure functions, one label per decision; copies come from the sender; test deliveries never print; errors are statuses and the reason lives in the call log; `Related: 0075, 0081, 0085`) and **ADR 0088 / D79** (one decision: the printed QR address is computed from the configured Kept web address, else the payload's `label_url` only when exactly `/l/<short_code>` on an http(s) host; `Related: 0033, 0081`). Index rows, register rows.
- [ ] **Step 6:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): route Kept deliveries through the rule set (1.9.0 P5a, #489)`.

---

### Task 9: Hub cap, burst, leak guards and call-log checks

**Files:**
- Modify: `backend/app/api/routes/kept_label.py` (the cap: the module `RateLimiter` singleton, key `"kept-webhook"`, 120 per minute via `check_and_consume_with_retry_after`; consumed **after** authentication, the duplicate check and validation, before `reserve`, so only deliveries that would act count and a replay storm of a captured valid request, answered as duplicates, never uses the cap; `429 rate_limit_exceeded` with `Retry-After`)
- Test: `backend/tests/integration/api/test_kept_label_webhook_burst.py`, `backend/tests/integration/api/test_kept_label_webhook_leaks.py`

**Interfaces:**
- Consumes: `app/services/rate_limiter.py: RateLimiter.check_and_consume_with_retry_after(key_id, *, limit_per_minute) -> tuple[bool, int]`; the fixture resets the singleton before each test.

- [ ] **Step 1: Write the failing tests:** burst: `test_a_burst_of_30_print_now_deliveries_is_accepted_and_every_job_row_exists_in_arrival_order` (job rows are created in arrival order; hand-off order to the queue is **not** promised, each deferred job completes in its own task), `test_every_answer_is_within_the_5_second_budget_with_a_slow_printer`, `test_the_121st_delivery_in_a_minute_is_429_with_retry_after_and_stores_nothing`, `test_duplicates_and_refusals_do_not_consume_the_cap`, `test_burst_of_parked_deliveries_stops_at_inbox_full_409`. Leaks: `test_canaries_never_appear_outside_the_declared_projection` (canaries in secret, signature value, delivery id, name, path and `serial` across every outcome 200, 202, 400, 401, 409, 413, 415, 422, 429, 503; captured application logs, response bodies and headers, the settings and secret routes, and the call-log row contain none of them except the declared projection fields `name` and `path` in the authenticated row; `params` is dropped by the projection and counted, `serial` is not declared), `test_call_log_row_has_no_signature_or_secret_header` (no request headers are stored), `test_authenticated_kept_rows_have_their_own_cap`, `test_kept_calls_are_not_replayable` (P3 replay answers `409 replay_not_allowed` for route `kept/label`).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the cap. **Step 4: Run.** PASS. Counter-tests: consume before authentication: the cap test for refusals fails; consume before the duplicate check: `test_duplicates_and_refusals_do_not_consume_the_cap` fails; log the delivery id in the route: the leak test fails.
- [ ] **Step 5:** commit `test(kept): burst, cap and leak guards for the label webhook (1.9.0 P5a, #489)`.

---

### Task 10: Rule tester: Kept samples and the label a decision would print

**Files:**
- Create: `backend/app/inbox/kept_samples.py` (`KEPT_SAMPLES: Mapping[Literal["thing","container","place"], dict]`, invented bodies derived from the fixture)
- Modify: `backend/app/inbox/rule_tester.py` (answers `label` when the source has a `preview`; the sentence for a decision says "copies as chosen in Kept" when `copies_from_source`, not "N copies"), `backend/app/api/routes/print_rules.py`, `backend/app/schemas/print_rules.py`, `backend/app/inbox/sources.py` (the Kept `preview`)
- Test: `backend/tests/unit/inbox/test_rule_tester_kept.py`, `backend/tests/integration/api/test_print_rules_test_kept.py`

**Interfaces:**
- Produces: `POST /api/v1/print-rules/test` for `kept` accepts `payload` (a raw Kept body, a sample, or a stored projection) and answers additionally `label: RawLabelData | None` (the winning decision's label; `null` for `skip` or an unreadable payload); `GET /api/v1/print-rules` lists `samples` per source; read-only: no line, no job, no call-log row, no idempotency row.

- [ ] **Step 1: Write the failing tests:** `test_tester_runs_a_raw_kept_body_through_extract_properties`, `test_tester_accepts_the_stored_projection_without_params` (the projected declared fields give the same properties as the full body except `params`, which the projection drops; the test states that), `test_tester_answers_the_label_of_the_winning_decision`, `test_tester_label_is_null_for_skip`, `test_tester_words_say_copies_as_chosen_in_kept`, `test_tester_writes_nothing`, `test_tester_is_admin_only`, `test_samples_listed_for_kept_only`, `test_samples_contain_no_real_data` (leak patterns find nothing).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the unchanged P3 tester tests. PASS. Counter-test: let the tester call `process_delivery`; `test_tester_writes_nothing` fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(rules): Kept samples and label preview in the rule tester (1.9.0 P5a, #489)`.

---

### Task 11: Frontend foundation: the webhook API client, secret generator, tab entry

**Files:**
- Create: `frontend/src/features/settings/integrations/keptWebhook.ts`, `keptSecret.ts`
- Modify: `frontend/src/features/settings/integrations/tabs.ts` (`TabId` gains `"webhook"`; `kept: [CONNECTION, WEBHOOK]`, label `msg\`Label webhook\``, stable id `webhook`), `frontend/src/api/schema.gen.ts`
- Test: `frontend/src/features/settings/integrations/keptWebhook.test.tsx`, `keptSecret.test.ts`

**Interfaces:**
- Produces: `generateWebhookSecret(): string` (64 lowercase hex from 32 `crypto.getRandomValues` bytes); `useKeptWebhook()`, `useSetKeptWebhookEnabled()`, `useSetKeptWebhookSecret()` (never retains the secret: `gcTime: 0`), `useRemoveKeptWebhookSecret()`, `useDropPreviousSecret()`; `/settings/integrations/kept/webhook` resolves; the first tab of `kept` stays `connection`.

- [ ] **Step 1: Write the failing tests:** `generateWebhookSecret returns 64 hex characters and never repeats`, `generateWebhookSecret uses getRandomValues and not Math.random`, `the secret mutation does not keep the secret in the query cache`, `useKeptWebhook maps the answer`, `kept lists the tabs connection and webhook and opens on connection`, `an unknown tab of kept redirects to connection`.
- [ ] **Step 2: Run** `pnpm vitest run <files>`. FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: use `Math.random`; the second test fails. **Step 5:** `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): Kept webhook client and tab entry (1.9.0 P5a, #489)`.

---

### Task 12: Shared Grocy settings blocks, the Kept tab "Label webhook" and the secret dialog (P5a-1, P5a-2)

**Files:**
- Create: `frontend/src/features/settings/integrations/shared/DefaultDecisionPanel.tsx`, `shared/LastCalls.tsx`, `shared/RulesSummary.tsx`, `frontend/src/features/settings/integrations/KeptWebhookTab.tsx`, `KeptSecretDialog.tsx`
- Modify: `frontend/src/features/settings/GrocyLabelSettings.tsx` (its private `DefaultFields`, `DefaultPanel` and `LastCalls`, hard-wired to `GROCY`, `GrocyDefaultDraft` and `grocy-calls-heading`, are extracted into the three shared components, parameterised by integration; Grocy renders the same DOM), `frontend/src/features/settings/integrations/tabs.ts`, `frontend/src/features/settings/webhooklog/words.ts` (`useLogWords().outcome` gains `test`; the new reasons `signature_missing`, `signature_malformed`, `signature_mismatch`, `timestamp_stale`, `secret_not_set`, `delivery_id_invalid`, `payload_invalid` get words), `frontend/src/i18n/locales/{en,de}/messages.po`
- Test: `frontend/src/features/settings/GrocyLabelSettings.test.tsx` and `grocyLabel.test.ts` **unchanged**, `shared/*.test.tsx`, `KeptWebhookTab.test.tsx`, `KeptSecretDialog.test.tsx`, `webhooklog/words.test.ts`, `frontend/e2e/kept-webhook.spec.ts`

**Interfaces:**
- Consumes: Task 11; the P4 Kept fake on `backend/tests/e2e_app.py` extended with the control route `POST /__e2e/kept-delivery`, which signs a delivery with the **plaintext secret read through the store's internal accessor inside the e2e app only** (the sealed store never returns it through the API) and posts it to the app.
- Produces: the three shared components, the tab and the dialog in the states of P5a-1 (`none`, `ok`, `rotated`, German) and P5a-2 (`generate`, `copied`, `copy-failed`, `rotate-confirm`, `rotate-shown`, `error`). Behaviour decided: the browser generates the secret, **saves it first**, then shows it once with **Copy** and the tick "I copied the secret" gating **Done**; a failed save shows the error and **no secret**; a refused clipboard (plain http) shows the secret selectable with the reason; closing without copying is allowed; rotation asks first and names the 60-minute overlap; the switch is disabled until a secret exists; a missing public URL shows "Set the public URL first" instead of the address; the three reminders (leave **Header name** empty, **Allow private addresses** in Kept, clocks in sync) stay visible; examples replace preset rules; the read-only rules summary links to the central rules page filtered to Kept.

- [ ] **Step 1: Load the design skills; open the four P5a mockup pages.**
- [ ] **Step 2: Write the failing tests:** shared: `DefaultDecisionPanel renders the Grocy block identically after the extraction` (the unchanged Grocy test files are the counter), `LastCalls lists the last five calls of an integration`, `RulesSummary is read-only and links to the rules page filtered to the integration`; tab: `the tab shows the address and copies it`, `a missing public URL shows the hint instead of an address`, `the switch is disabled until a secret exists`, `generate and set secret saves before it shows the secret`, `a failed save shows the error and no secret`, `copy failure shows the secret selectable with the reason`, `done stays disabled until the copied tick is set`, `rotate asks first and names the 60 minute overlap`, `the rotated state shows the previous secret countdown and remove previous`, `remove secret also switches the webhook off`, `the secret never appears in the DOM or query cache after the dialog closes`, `the three setup reminders are always visible`, `the German strings fit`, `the log words include test and the new reasons`; e2e: `a signed delivery posted by the control route appears as the last call and in the cart once the webhook is enabled`, `the dialog primary button and the field stay inside a 390 x 500 viewport`.
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** to the mockups. **Step 5: Run** unit and e2e files; screenshots at 1280 and 390 px, light and dark. PASS. Counter-test: render the secret from query data after close; the cache/DOM test fails.
- [ ] **Step 6:** `pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`, `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): Kept label webhook settings and secret dialog (1.9.0 P5a, #489)`.

---

### Task 13: Rule editor and tester with the Kept source (P5a-3a, P5a-3b)

**Files:**
- Modify: `frontend/src/features/settings/rules/RuleEditor.tsx` (when the source reports `copies_from_source`, the copies stepper becomes the read-only box "As chosen in Kept"; decisions save `copies: 1`), `RuleTester.tsx` (the sample picker from the source's `samples`, paste mode, recorded test webhooks from the call log, the winning decision's `label` rendered with the existing render-preview client; `decisionText` says "copies as chosen in Kept" for Kept), the rule list group name, `messages.po`
- Test: `frontend/src/features/settings/rules/RuleEditor.kept.test.tsx`, `RuleTester.kept.test.tsx`, `frontend/e2e/kept-rules.spec.ts`

**Interfaces:**
- Consumes: Task 10 (`label`, `samples`), the `copies_from_source` flag of Task 8.

- [ ] **Step 1: Load the design skills; open P5a-3a (`editor`, `properties`) and P5a-3b (`sample`, `paste`, `log`) and their `390x500` shots.**
- [ ] **Step 2: Write the failing tests:** `the Kept editor lists the seven properties with their operators`, `copies is a read-only note for Kept and a stepper for Grocy`, `a Kept decision saves copies as one`, `the tester offers a sample for each kind`, `the tester renders the label of the winning decision without printing`, `a recorded test webhook can be chosen as input`, `the tester decision text says copies as chosen in Kept`, e2e `a rule for containers sends the sample to the sheet printer and the tester says so` (keyboard-open shot for the editor).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run.** PASS; screenshots. **Step 6:** i18n, lint, typecheck; commit `feat(frontend): rule editor and tester for Kept (1.9.0 P5a, #489)`.

---

### Task 14: End-to-end with the signing sender, and the hostile-input sweep

**Files:**
- Create: `frontend/e2e/helpers/keptSender.ts` (signs with Node `crypto` exactly as `tests/helpers/kept_sender.py`), `backend/tests/e2e/__init__.py`, `backend/tests/e2e/test_kept_label_end_to_end.py`

**Interfaces:**
- Consumes: everything above on the e2e app with fake printers (`kept_rig`).

- [ ] **Step 1: Write the failing tests:** `test_signed_thing_delivery_prints_on_the_roll_and_a_second_device_sees_a_parked_container`, `test_three_container_deliveries_then_one_sheet_run_from_the_cart`, `test_rotation_keeps_the_old_secret_valid_for_an_hour_then_refuses_it` (clock control), `test_test_webhook_sample_prints_nothing_and_appears_in_the_call_log`, `test_hostile_text_is_inert` (markup, control characters and 10 000 characters in a name reach the cart, call log view, tester and label as bounded text only), `test_the_node_and_python_senders_agree` (same body, secret and `t` give the same header).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement the helpers and fakes only.** **Step 4: Run.** PASS. Counter-test: let the Node helper sign the re-serialised body; the agreement test fails.
- [ ] **Step 5:** commit `test(kept): end-to-end label webhook with a signing sender (1.9.0 P5a, #489)`.

---

### Task 15: Ship gate: whole-branch review and the external bot gate

**Files:**
- Modify: whatever the reviews find; this plan's checkboxes

- [ ] **Step 1:** whole-branch review on the most capable model with the repository and the four lenses: Taint (can the secret, a signature, a delivery id or a body field reach a log, an answer or the call log beyond the declared projection), Outcome (run the route against the three fixtures and the real-shaped test body, compare printed output with the plugin's), unchanged dependencies (the Grocy route after the extraction, `accept_deferred_job` for every other caller, the call-log middleware, `AuthContext.source` consumers, the settings store's binding logic), Runtime/temporal (reserve-first ordering, crash window, the rotation window, clock skew, the cap). Add the self-check: grep every newly referenced name, route, setting key and error code for a definition.
- [ ] **Step 2:** open the PR into `milestone/1.9.0` (title `feat(kept): receive Kept label webhooks (1.9.0 P5a, #489)`, description with `Closes #489`, the Decision section, ADRs 0085 to 0088); wait for CI with `wait-pr.sh --request-codex`; fix every Codex and Copilot finding (Minor too), re-request after each fix.
- [ ] **Step 3:** write the audit brief for the 1.9.0 release audit in the PR description: target spec 10 (forged and replayed requests, the call log's `Authorization` blind spot, secret handling, hostile text, the cap, reserve-first and the crash window, the executor extraction).
- [ ] **Step 4:** rebase only on request; after any rebase re-run Tasks 5 to 9 tests (a rebase makes review results stale). Merge only on green CI, resolved findings and the maintainer's go.

---

### Task 16: Release candidate recipe check and documentation (en, de)

**Files:**
- Modify: `website/src/content/docs/integrations/kept.md` and `de/integrations/kept.md` (section "Receive labels from Kept": the address, the **Label webhook** tab, secret and rotation, the three reminders, the meaning of `401`/`503`/`422` and where the reason lives, three example rules for roll, tape and sheet, copies from Kept, no retry from the Jobs page for a Kept sheet job), `website/src/content/docs/integrations/webhooks.md` and `de/…` (the Kept route), `backend/app/integrations/kept/README.md`, `README.md` (one line), `docs/learnings/print-feasibility.md` (after the operator's hardware report)
- Test: `pnpm -C website build`, `pnpm -C website check:openapi`, `sh docs/designs/1.9.0/src/leakcheck.sh`

- [ ] **Step 1: Docs (en, de).** From spec sections 6, 7, 10 and 15, in the style of the Grocy page; every code and header name exactly as in the spec; no real host. State that Kept's **Header name** is ignored and must stay empty, that **Allow private addresses** is an instance-wide Kept admin switch, that `copies` above 10 is refused, and that behind Pangolin or another proxy **the path `/api/v1/webhook/kept/label` must bypass SSO** (the signature is its authentication) and that the endpoint is public until the 1.9.0 release audit.
- [ ] **Step 2: RC recipe check.** On a 1.9.0 release candidate that contains P5a, run spec section 15 against the operator's Kept 1.14.15: (1) enable and set the secret, (2) Kept **Test webhook** answers `200` and the log shows `kept/label`, outcome `test`, nothing in the cart, (3) a real container label parks in the cart, (4) three rules print a thing on the QL roll, a place on the P-touch and a container on a sheet, (5) a repeated Kept print API call with the same `Idempotency-Key` prints once, (6) rotation with the overlap. Record each result and the exact status Kept showed; if a step differs from the recipe, fix the recipe and the spec in the same commit. The builder asks the operator for the hardware prints and status screenshots; nothing is claimed that was not observed.
- [ ] **Step 3: Closing.** Tick every box of #489, comment the result with links (PR, docs, ADRs), and close #489 only after Step 2 passed and the box count is 0. #543 keeps job grouping, the compartment move and per-job previews. Add the operator's print results to `docs/learnings/print-feasibility.md` (made-up names, size, result).
- [ ] **Step 4:** `pnpm -C website build`, the leak check; commit `docs(kept): receive Kept labels, setup and recipe (1.9.0 P5a, #489)`.

---

## Self-review notes (not tasks)

- **Spec coverage:** 6.1 route and statuses (7, 8, 9); 6.2 signature (5); 6.3 once only, reserve first (6, 8); 6.4 executor, per-decision labels, copies (1, 8); 6.5 secret lifecycle and keys (4, 11, 12); 7 test probe (7); 8.1 to 8.5 (3, 8); 8.6 and bursts (8, 9); 9 settings, API, tester (4, 10); 10 security (5, 7, 9, 14, 15); 11 no migration, outcome mapping (6); 12 follow-up (#543); 13 tests (Review Focus pinned); 14 UI (11 to 13); 15 recipe (16); 16 ADRs (3 to 8).
- **Spec gaps found while planning**, each in a task or amended in the spec: print options for the deferred path, narrowed to non-default per-kind settings and a PT fallback (Task 2); reserve-first once-only with halves and the outcome mapping instead of a "same transaction" claim (Task 6, spec 6.3); delivery id alone, no 409 (Task 6); settings keys outside the Kept URL binding and the managed-keys refusal (Task 4); epoch int for the expiry (Task 4); `AuthContext.source` literal (Task 7); `replay_not_allowed` for Kept calls (Task 9); the Kept sheet job is not retryable from the Jobs page (Task 1); `params` dropped by the call-log projection and no header storage (Tasks 9, 10, spec 7 and 11); save-first secret dialog per the mockups (Task 12); audit at the release and the spec's approval line (spec amended).
- **Counter-tests** name the layer that fires (distinct reason, code or test), per the package convention.
