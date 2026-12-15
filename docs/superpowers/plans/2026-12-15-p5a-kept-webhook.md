<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P5a Kept Label Webhook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Receive Kept's signed `label.print` deliveries, route each one through the Kept rule set to a roll, tape or sheet printer or into the print inbox, and let an admin set it all up on the Kept settings page, so the operator can test Kept to Labelyard to printer on a 1.9.0 release candidate.

**Architecture:** One public route `POST /api/v1/webhook/kept/label` authenticates by the `Kept-Signature` HMAC alone (no hub key), accepts each delivery at most once (delivery id and signed message remembered in `inbox_idempotency`), builds the label from the payload with the same pure functions as the P4 Kept plugin, and executes the rule set's decisions through a source-neutral executor extracted from the Grocy route. Test deliveries authenticate fully and then stop. Settings, secret rotation and the setup UI live in a new `webhook` tab of the Kept settings page.

**Tech Stack:** FastAPI, pydantic, SQLModel (no new migration), `hmac`/`hashlib`, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md` (approved 2026-12-15). "Spec 6.3" below means its section 6.3. **Mockups:** `docs/designs/1.9.0/p5a-01` to `p5a-03b` (approved 2026-12-15; PR #544). **Closes:** #489 with this package; job grouping, the compartment move and per-job previews are #543 (milestone 1.10.0, needs keptinventory/kept#421) and are not built here.
**Builds on:** P3 (merged: `app/inbox/*`, `app/api/webhook_call_log.py`, `app/inbox/idempotency.py`) and the P4 Kept part, which **lands as its own PR into `milestone/1.9.0` before this branch starts** (P4 Tasks 1, 8a, 11a, 12a, 18, 19, 20). P5a branches off `milestone/1.9.0` after that PR is merged; if it is not merged yet, stack on `feat/1.9.0-p4` at the Task 20 commit and rebase. Interfaces consumed from P4, named as that plan fixes them: `capabilities.py` (`CAPABILITIES["kept"]`), `app/integrations/kept/codes.py: fold_short_code(value: str) -> str | None`, `app/integrations/kept/plugin.py: KeptPlugin(StoreBoundPlugin)` with `is_configured()`, `app/integrations/kept/lines.py: clean_name_line(name: str) -> str`, `container_lines(name, brand, model, code) -> tuple[str, str, str]`, `place_lines(name, path, code)`, `thing_lines(name, brand_model, place_path, code)`, `line_map(kind: Literal["container","place","thing"]) -> LineMap`; settings `integrations.kept.url`, `.web_url`, `.token`, `.timeout`, `integrations.kept.label.<kind>.{content_type,layout_preset,orientation,copies}` and `LookupResult.extra["label_defaults"]`; `app/integrations/details.py: build_fields`; the frontend `useLookupApps`, the `/info`-driven test helper of 11a, `kept` in `INTEGRATION_APPS` and the connection tab (Task 20). **First read step of Task 3:** open the merged P4 files and confirm the exact parameter types of `place_lines` and `thing_lines` (the P4 plan fixes names, not the type of `path`); the plan keeps their meaning if a type differs.

## Global Constraints

- Branch `feat/1.9.0-p5a` off `milestone/1.9.0` (after the P4 Kept PR); PR targets `milestone/1.9.0`. The spec and plan stay on `docs/1.9.0-p5a-kept-webhook` (PR #544) until it merges.
- Decision labels: ADRs, register rows and code comments cite only the public register labels (D76 onward for P5a). The milestone-design labels D1, D2, D21 mean other decisions in the register; write "milestone decision D2" where needed, never a bare label in an ADR header or a code comment.
- ADR numbers: P3 took 0074 to 0076, P4 takes 0077 to 0084 (D68 to D75). P5a starts at **0085 / D76**; re-check `docs/decisions/`, the README index and open PRs before each number. Numbers are as the spec reserves them and are taken in file order so the index never has a gap: 0085/D76 signature authentication (Task 5), 0086/D77 accepted once (Task 6), then 0087/D78 Kept rule source, copies from the sender, test deliveries, real error statuses and 0088/D79 QR address, both in Task 8 (0088 documents the rule built in Task 3). The owner side (this builder, on the owner's decision) writes each ADR inside its task, from `docs/decisions/_template.md`, English, one decision, about one screen, only `Supersedes`/`Related` relations, plus the README index row and `register.md` row; guards: `backend/tests/unit/test_adr_index.py`, `test_decision_register.py`.
- Every review finding (Critical, Important AND Minor) is fixed in the fix round of its task, never parked; no collect or triage issues.
- Checkboxes of #489 are ticked as soon as an item is done and must be 0 open before closing: `gh issue view 489 --repo strausmann/labelyard --json body -q '[.body|scan("- \\[ \\]")]|length'`.
- Locally only lint, format, type check, the changed or new test files and counter-tests run; the full suite runs in CI (Vitest/Playwright likewise: changed files).
- English prose in every repo artifact. Website pages in en and de (`website/src/content/docs/integrations/…` and `…/de/integrations/…`); app strings get de and en entries (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`).
- Commit author `projects@strausmann.ch`; no Claude trailers; Conventional Commits with `(1.9.0 P5a, #489)`; explicit paths, never `git add -A`; read `git status --short` before every commit; never add files under `.superpowers`.
- No real data anywhere: hosts `*.example.invalid`, the canary names `Zed Canary`, the invented test body of spec 8 (host `kept.example.invalid`). Run the leak grep of `docs/designs/1.9.0/src/leakcheck.sh` on docs.
- Values copied from the spec, verbatim: body cap **64 KiB**; signature header at most **200 bytes**, form `t=<digits>,v1=<64 lowercase hex>`; timestamp window **300 s** both ways; previous secret valid **60 minutes**; secret **32 to 256 printable ASCII characters, no spaces**; delivery id **1 to 128 printable ASCII**; hub cap **120 accepted deliveries per minute** (`429` with `Retry-After`); answer within **5 s**; copies **1 to 10 accepted, above 10 `422 kept_copies_too_many`**; status codes and code names of spec 6.1.
- No new Alembic revision. If Task 4 finds the settings store cannot hold the secrets, stop and amend the plan (spec 9.1 names the fallback table) instead of adding one silently.
- After every API change regenerate `frontend/src/api/schema.gen.ts` **and** `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`) and commit both with the task.
- Every mutation (idempotency record, settings write, line, job) is tested with happy, refusal and storage-error cases; every outbound call is none (the receiver calls nothing). Each regression test is run once against the unfixed code (counter-test), the result noted in the commit body, and the counter-test must show **which layer fired** (distinct error code or reason).
- Fixed error texts (ADR 0068): no secret, signature, delivery id, body field, printer name or address in any answer, application log line or exception text. Logs carry type names, line ids and outcomes only (`app/inbox/safe_log.py`, `log_value`).
- Test directories need `__init__.py`; new route files join OpenAPI with fixed error codes and `backend/tests/unit/api/test_route_auth_coverage_guardrail.py` (Task 8).
- UI tasks load `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native` first; the abnahme check is `impeccable:impeccable`; every field is checked with the on-screen keyboard open on a 390 px short viewport (the mockups' `390x500` shots are the reference); dialogs are bottom sheets on phones.
- Hardware results go into `docs/learnings/print-feasibility.md` after a real print, from the operator's report; the builder asks for the print and never fakes it.
- The 6-phase security audit is not part of this package's merges; it runs once at the 1.9.0 release (operator rule) with the receiver on its list (spec 10 is the target). Task 15 prepares the audit brief.

## Review Focus

1. A body that is valid JSON but whose signature covers different bytes (re-serialised, extra whitespace, other key order) and a header with two `v1=` values: only exact raw bytes verify (Task 5 `test_resigned_whitespace_variant_refused`, Task 8).
2. The same signed message resent with a fresh `Kept-Delivery`, and Kept's **Try again** with the same delivery id after a `503`: the first prints once, the second prints once, neither twice (Task 6, Task 9).
3. `test` in the body versus the `Kept-Test` header: body `true` without the header and body `false` with the header (Task 7 `test_body_decides_not_the_header`).
4. Hostile text: a name with control characters or 10 000 characters, a `label_url` that is `/l/` of another code, carries user info, or points elsewhere, `kind` unknown, `copies` 0, 11, 99 (Task 3).
5. A burst of 30 deliveries, the 121st in a minute, a full inbox, a print-now to a disabled printer: arrival order kept, `429`/`409`/`503` leave nothing stored (Task 10). On a phone, clipboard refused over plain http and a failed secret save must never show a secret that was not saved (Task 12).

---

### Task 1: Extract the source-neutral executor from the Grocy route

**Files:**
- Create: `backend/app/inbox/execute.py`
- Modify: `backend/app/inbox/grocy_execute.py` (keeps `_park`, `_accept`, `process_label`, `require_enabled`, Grocy error texts; imports the rest), `backend/app/sheets/grocy_sheet.py` (`GrocySheetLabels.accept` and `record_failed` gain a keyword `source: str = "grocy"` stored in the job payload and used for the sheet's recorded source and purpose; the recovery check `is_grocy_sheet_label` accepts the payload sources `grocy` and `kept`), `backend/app/inbox/replay.py` (imports only)
- Test: `backend/tests/unit/inbox/test_execute.py`, the existing `backend/tests/unit/inbox/test_grocy_execute.py`, `backend/tests/integration/api/test_grocy_label*.py` and `test_inbox_*` files **unchanged**

**Interfaces:**
- Produces (`execute.py`): the dataclasses `TapeTarget(service)`, `PageTarget(printer, sheet_type)`, `PreparedDecision(decision, rule_id, target=None, intended_printer_id=None)` and `ExecutionResult(outcome, item_ids, job_ids)` moved unchanged; `@dataclass(frozen=True) class RefusalTexts: printer_code: str; printer_text: str; sheet_code: str; sheet_text: str`; `async def prepare(request, session, auth: AuthContext, decisions: list[ResolvedDecision], *, rule_id: UUID | None, texts: RefusalTexts) -> list[PreparedDecision]` (the former `prepare` and `_print_target`, the 503 codes now taken from `texts`); `def combine(*, printed: bool, parked: bool, duplicate: bool) -> Outcome`; `def choose(rule_set, properties)` and `def decide(rule_set, properties)` moved unchanged; `Outcome = Literal["printed","parked","mixed","skipped","duplicate","rejected"]`. `grocy_execute` re-exports each moved name so no import elsewhere changes, and passes `RefusalTexts("grocy_label_printer_unavailable", ..., "grocy_label_sheet_type_unavailable", ...)` with today's texts byte for byte.

- [ ] **Step 1: Write the failing tests** in `test_execute.py`: `test_prepare_uses_the_refusal_texts_it_is_given` (a fake texts object yields its own codes for an unknown printer and for a page printer without a sheet type), `test_prepare_checks_every_print_now_before_returning`, `test_unknown_printer_refused_before_the_access_check`, `test_combine_table` (every cell of printed/parked/duplicate to outcome), `test_choose_skips_a_rule_the_engine_cannot_evaluate`.
- [ ] **Step 2: Run** `pytest backend/tests/unit/inbox/test_execute.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Move** the generic parts per the Interfaces; edit nothing else. The sheet module change is the `source` keyword and the recovery check only.
- [ ] **Step 4: Run** `test_execute.py` plus the **unchanged** Grocy files named above. Expected: PASS with zero edits to those files. Counter-test: change one Grocy error text in the `RefusalTexts` passed by `grocy_execute`; the unchanged Grocy integration test for that 503 fails (proves the layer).
- [ ] **Step 5:** `ruff check`, `ruff format --check`, `mypy` on the touched files; commit `refactor(inbox): source-neutral decision executor (1.9.0 P5a, #489)`.

---

### Task 2: Print options through the deferred tape path

**Files:**
- Modify: `backend/app/services/print_service.py` (`accept_deferred_job(..., options: PrintOptions | None = None)`; the options' `orientation` and `layout_preset` are stored in the job payload and used by `_complete_deferred` / `_resolve_layout_for` instead of the fixed `ALONG`), `backend/app/inbox/grocy_execute.py` (passes nothing: Grocy unchanged)
- Test: `backend/tests/unit/services/test_print_service_deferred_options.py`

**Interfaces:**
- Consumes: `PrintOptions` (`app/schemas/print_request.py`), `_resolve_layout_for(tape_mm, content_type, options)`.
- Produces: `accept_deferred_job(raw, *, content_type, source_app, api_key_id, source_ip, retry_of=None, options: PrintOptions | None = None) -> UUID`. `None` keeps today's behaviour exactly. Spec gap closed here: the P4 per-kind defaults (QL 62 mm continuous, `across`, `compact`) must reach a webhook print the way they reach a print from the dialog.

- [ ] **Step 1: Write the failing tests:** `test_options_none_keeps_orientation_along` (existing behaviour), `test_options_reach_the_resolved_layout` (QL 62 mm continuous with `across` and `compact` renders the container label with those values), `test_options_survive_a_restart_recovery` (the stored payload carries them), `test_options_for_a_tape_without_the_choice_are_ignored_like_the_dialog` (a PT 12 mm printer ignores `across`).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the keyword and the payload keys. **Step 4: Run** the file and the existing deferred-job tests. PASS. Counter-test: pass the options but resolve with `ALONG`; `test_options_reach_the_resolved_layout` fails.
- [ ] **Step 5:** commit `feat(print): deferred jobs carry print options (1.9.0 P5a, #489)`.

---

### Task 3: Kept payload schema, label builder, QR address and ADR 0088

**Files:**
- Create: `backend/app/schemas/kept_label.py`, `backend/app/integrations/kept/label.py`
- Modify: `backend/app/integrations/kept/plugin.py` (`lookup` builds its `RawLabelData` through `build_kept_label`)
- Test: `backend/tests/unit/integrations/test_kept_label_payload.py`, `backend/tests/unit/integrations/test_kept_label_builder.py`, `backend/tests/fixtures/kept_label_test_delivery.json` (the invented body of spec 8, host `kept.example.invalid`)

**Interfaces:**
- Consumes: `fold_short_code`, `container_lines`, `place_lines`, `thing_lines`, `line_map`, `clean_name_line`, the `integrations.kept.web_url` setting, `to_snapshot`/`RawLabelData`.
- Produces (`kept_label.py`): `class KeptLabelPayload(BaseModel)` (`extra="ignore"`) with the bounded fields of spec 8.1: `event: Literal["label.print"]`, `kind: Literal["thing","container","place"]`, `short_code`, `label_url` (at most 500), `name` (1 to 512, controls removed), `path: list[str]` (at most 20 of at most 200), `location: Location(name)`, `copies: int` (1 to 99), `params: dict[str,str]` (at most 20, name `[A-Za-z0-9_.-]`, value at most 200), `details: Details(type, brand, model, place_kind, tags)` (all optional, bounded), `test: bool = False`; `KeptLabelAccepted(outcome: Literal["printed","parked","mixed","skipped","duplicate","test"], item_ids: list[UUID], job_ids: list[UUID])`; `class KeptCopiesError(ValueError)`; `def copies_for_line(payload) -> int` (1 to 10, else `KeptCopiesError`).
- Produces (`label.py`): `class KeptLabelRejected(ValueError)` (fixed code `kept_label_invalid`); `def qr_address(web_url: str, label_url: str, code: str) -> str` (spec 8.3: `<web_url>/l/<code>` when `web_url` is set; else `label_url` only if http(s), host, no user info, query or fragment, path exactly `/l/<code>`); `def build_kept_label(kind, *, name, brand, model, place_path: list[str], code: str, qr_url: str, content_type: ContentType) -> RawLabelData` (the one function the plugin and the receiver both call; B11); `def place_path_of(path: list[str]) -> list[str]` (drops the first element, the location name, B12); `def label_from_payload(payload: KeptLabelPayload, *, web_url: str, content_type: ContentType) -> RawLabelData`; `def properties_of(payload: KeptLabelPayload) -> dict[str, Any]` (spec 8.5: `kind`, `type`, `place_kind`, `location`, `tags` joined `, `, `copies`, `params` as `name=value` joined `; `; a missing value leaves the property out).

- [ ] **Step 1: Write the failing tests.** Payload: `test_real_test_delivery_validates` (the fixture: `kind` thing, `test` true, `details.container` ignored), `test_unknown_fields_ignored_and_not_kept`, `test_event_other_than_label_print_refused`, `test_kind_unknown_refused`, `test_copies_bounds` (0 refused, 1, 10 accepted by `copies_for_line`, 11 and 99 raise `KeptCopiesError`), `test_name_control_characters_removed_and_bounded`, `test_params_bounds_and_names`, `test_short_code_folds_hyphen_and_case_or_refuses`. Builder: `test_qr_with_web_url_ignores_the_payload_address`, `test_qr_without_web_url_accepts_only_the_exact_shape` (table: other code, `http` and `https` accepted, user info, query, fragment, host missing, path `/l/K7D2QX/`, a `javascript:` value, 600 characters: all refused except the two shapes), `test_container_place_thing_labels_equal_the_plugin_label` (same inputs through `lookup` and through `label_from_payload` give the same `RawLabelData`, table from the #173 examples), `test_place_path_drops_the_location_name`, `test_fewer_lines_for_smaller_content_types` (`qr_two_lines` keeps lines 1 and 2, `qr_one_line` line 1, `qr_only` none), `test_properties_table` (the fixture gives `kind=thing`, `type="Power tool"`, `tags="tools"`, `copies=1`, `params` absent when `{}` is empty text, `location="Home"`), `test_snapshot_never_holds_serial_condition_lifecycle_or_purchase`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the two modules; `plugin.lookup` delegates to `build_kept_label` so one implementation serves both feeders; read P4's merged files first and keep their public names.
- [ ] **Step 4: Run** the new files plus P4's `test_kept_label.py` and `test_kept_lines.py` unchanged. PASS. Counter-test: have `label_from_payload` build lines with its own copy of the cleaning; `test_container_place_thing_labels_equal_the_plugin_label` fails.
- [ ] **Step 5:** commit `feat(kept): payload schema, label builder and QR address (1.9.0 P5a, #489)` (its ADR 0088 is written in Task 8).

---

### Task 4: Webhook settings, secret lifecycle service and admin API

**Files:**
- Create: `backend/app/integrations/kept/webhook_secret.py`, `backend/app/api/routes/kept_webhook_admin.py`
- Modify: `backend/app/settings_store/registry.py` (four keys under `integrations.kept.label_webhook.`: `enabled` bool default false, `secret` secret, `secret_previous` secret, `secret_previous_until` int epoch seconds (the store has no datetime kind); the frozenset `MANAGED_KEYS` of the three secret keys), `backend/app/settings_store/store.py` (the generic path refuses `MANAGED_KEYS`), `backend/app/api/routes/settings_api.py` (maps that refusal to `422 setting_managed`), `backend/app/services/cleanup_task.py` (drops an expired previous secret), `backend/app/main.py` (router)
- Test: `backend/tests/unit/integrations/test_kept_webhook_secret.py`, `backend/tests/integration/api/test_kept_webhook_admin.py`

**Interfaces:**
- Produces (`webhook_secret.py`): `class KeptWebhookSecrets` built from the settings store and a clock: `def candidates(self) -> list[bytes]` (the current secret, then the previous one only while `now < secret_previous_until`; empty when none is set); `async def rotate(self, session, secret: str) -> Rotation` (validates 32 to 256 printable ASCII without spaces, else `KeptSecretInvalidError`; moves the current secret to the previous slot with `until = now + 3600`; a first secret has no previous); `async def remove(self, session)` (removes both and sets `enabled` false); `async def drop_previous(self, session)`; `def fingerprint(self) -> str | None` (first 8 hex of `SHA-256("labelyard-kept-webhook:" + secret)`); `def previous_valid_until(self) -> int | None`. `@dataclass(frozen=True) class Rotation: fingerprint: str; previous_valid_until: int | None`.
- Produces (admin API, scope `admin`, spec 9.2): `GET /api/v1/integrations/kept/label-webhook` -> `{enabled, url, secret_set, fingerprint, previous_valid_until, last_call}` (`url` is `<public_url>/api/v1/webhook/kept/label`; `last_call` the newest `webhook_calls` row of route `kept/label`: time, outcome, reason only); `PUT .../label-webhook` `{enabled}` (`422 secret_required` when enabling without a secret); `PUT .../label-webhook/secret` `{secret}` -> `{fingerprint, previous_valid_until}`, never the secret; `DELETE .../secret`; `DELETE .../secret/previous`. Fixed error codes: `secret_invalid` (422), `secret_required` (422).

- [ ] **Step 1: Write the failing tests:** unit: `test_first_secret_has_no_previous`, `test_rotation_moves_current_to_previous_for_60_minutes`, `test_previous_not_a_candidate_after_expiry` (clock moved 3601 s), `test_drop_previous_removes_it_at_once`, `test_secret_length_and_characters` (31, 32, 256, 257 characters, a space, a non-ASCII character, a leading space), `test_fingerprint_changes_on_rotation_and_reveals_nothing` (equals the documented hash of the first 8 hex), `test_remove_disables_the_webhook`, `test_the_store_never_returns_the_secret` (`describe()` shows set or not). API: `test_put_secret_answers_fingerprint_only` (the secret value appears nowhere in the response, in `caplog`, or in a following `GET`), `test_enable_without_secret_422`, `test_admin_scope_required_for_every_route` (`print` and `inbox` keys refused), `test_generic_settings_route_refuses_the_managed_keys` (`PUT /api/v1/settings` with a secret key gives `422 setting_managed`), `test_last_call_has_no_payload_fields`, `test_cleanup_drops_an_expired_previous_secret`, `test_secret_saved_sealed_at_rest` (the raw database row is not the plaintext).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** One transaction per rotation; the previous slot is written together with the new current secret.
- [ ] **Step 4: Run.** PASS. Counter-test: let `candidates()` ignore the expiry; `test_previous_not_a_candidate_after_expiry` fails; let `PUT .../secret` echo the secret; the no-secret-in-response test fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): label webhook settings and secret rotation (1.9.0 P5a, #489)`.

---

### Task 5: Signature verification and ADR 0085

**Files:**
- Create: `backend/app/integrations/kept/signature.py`, `backend/tests/helpers/kept_sender.py`, `docs/decisions/0085-the-kept-label-webhook-is-authenticated-by-its-signature-alone.md`
- Modify: `docs/decisions/README.md`, `register.md` (D76)
- Test: `backend/tests/unit/integrations/test_kept_signature.py`

**Interfaces:**
- Produces (`signature.py`): `class SignatureRefused(Exception)` with `reason: Literal["signature_missing","signature_malformed","signature_mismatch","timestamp_stale","secret_not_set"]` (the reason goes to the call log, never into the answer); `@dataclass(frozen=True) class VerifiedSignature: timestamp: int; digest: str` (`digest` is the SHA-256 hex of the whole header value); `def verify(header: str | None, raw_body: bytes, secrets: Sequence[bytes], *, now: int) -> VerifiedSignature` implementing spec 6.2 exactly: at most 200 bytes, `t=<digits>,v1=<64 lowercase hex>` (further `v1=` values tried, other parameters ignored), `|now - t| <= 300`, `hmac.compare_digest` on bytes over `b"<t>." + raw_body`, every candidate secret tried.
- Produces (`tests/helpers/kept_sender.py`): `def sign(body: bytes, secret: str, *, t: int) -> str` (the header value), `def kept_headers(body: bytes, secret: str, *, t: int, delivery: str, test: bool = False) -> dict[str, str]` (`Content-Type`, `Kept-Event: label.print`, `Kept-Delivery`, `Kept-Signature`, and `Kept-Test: true` only when `test`), `def delivery_body(kind="thing", **overrides) -> bytes` built from the fixture of Task 3.

- [ ] **Step 1: Write the failing tests:** `test_valid_signature_verifies`, `test_one_flipped_body_byte_refused`, `test_resigned_whitespace_variant_refused` (the same JSON re-serialised verifies against its own signature only), `test_missing_header_reason_signature_missing`, `test_malformed_table` (`t=` only, uppercase hex, 63 and 65 hex characters, non-digit `t`, 201 bytes, empty `v1`: all `signature_malformed`), `test_wrong_secret_reason_mismatch`, `test_no_secret_reason_secret_not_set`, `test_timestamp_window` (now minus 300 and plus 300 accepted; 301 each way `timestamp_stale`), `test_second_v1_value_is_tried` (a first wrong value and a second right one), `test_previous_secret_candidate_verifies`, `test_stale_and_mismatch_are_different_reasons_but_the_same_answer_class` (reasons differ; both are `SignatureRefused`), `test_compare_is_constant_time` (static guard: the module imports `hmac.compare_digest` and contains no `==` on digest strings).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** `verify`; compute the HMAC for every well-formed header so mismatch and stale cost the same.
- [ ] **Step 4: Run.** PASS. Counter-tests: verify over `json.dumps(json.loads(body))` instead of the raw bytes: `test_resigned_whitespace_variant_refused` fails; widen the window to 600: the 301 s case fails.
- [ ] **Step 5: ADR 0085 / D76** (one decision: the Kept label webhook authenticates by `Kept-Signature` alone, over the raw bytes, 300 s window, constant-time compare; the secret is chosen in the browser, sealed, never returned, rotated with a 60-minute overlap; the receiver acts as the fixed `kept-webhook` principal bounded by admin rules; `Related: 0017, 0049, 0059, 0073, 0076`; settles milestone decision D2). Index row, register row. Commit `feat(kept): signature verification (1.9.0 P5a, #489)`.

---

### Task 6: Accepted once, and ADR 0086

**Files:**
- Create: `backend/app/integrations/kept/once.py`, `docs/decisions/0086-a-signed-kept-delivery-is-accepted-once.md`
- Modify: `backend/app/inbox/idempotency.py` (only if `lookup`/`remember` need a `scope`-prefix helper; otherwise untouched), `docs/decisions/README.md`, `register.md` (D77)
- Test: `backend/tests/unit/integrations/test_kept_once.py`

**Interfaces:**
- Consumes: `idempotency.lookup(session, scope, body_hash)`, `idempotency.remember(session, scope, body_hash, *, item_id, outcome, job_ids)` (a lost race returns a hit with `replayed` set and the caller rolls back its own work), `IdempotencyConflictError`.
- Produces (`once.py`): `def delivery_scope(delivery_id: str) -> str` (`"kept-webhook:" + id`); `def signature_scope(digest: str) -> str` (`"kept-webhook-sig:" + digest`); `def delivery_id_valid(value: str | None) -> bool` (1 to 128 printable ASCII); `async def find_earlier(session, *, delivery_id: str, body_hash: str, digest: str) -> IdempotencyHit | None` (the delivery key first, then the signed-message key; same delivery id with another body hash raises `IdempotencyConflictError`); `async def remember_accepted(session, *, delivery_id, body_hash, digest, outcome: str, item_id: UUID | None, job_ids: Sequence[str]) -> IdempotencyHit` (writes both rows, never raises on a lost race of the second row).
- Decision recorded here (amends spec 6.3's "same transaction"): a **parked** delivery writes its line and both records in one write transaction; a **print-now** delivery accepts its jobs first and then writes the records in their own transaction (jobs live in another store), so a crash between the two can print twice on a manual retry; accepted, because Kept never retries by itself.

- [ ] **Step 1: Write the failing tests:** `test_same_delivery_and_body_is_a_duplicate_with_the_first_ids`, `test_same_signed_message_with_a_fresh_delivery_id_is_a_duplicate`, `test_same_delivery_other_body_is_a_conflict`, `test_only_accepted_deliveries_are_remembered` (a refusal path writes nothing), `test_lost_race_returns_the_winner` (two concurrent `remember_accepted` give one effect), `test_records_hold_hashes_only` (no delivery id or digest in plain text beyond the scope key shape; no body), `test_delivery_id_validity_table` (0, 1, 128, 129 characters, a control character, non-ASCII, `None`), `test_records_expire_with_the_inbox_idempotency_days` (the existing purge removes both prefixes).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: key on the delivery id alone: `test_same_signed_message_with_a_fresh_delivery_id_is_a_duplicate` fails; remember a refusal too: `test_only_accepted_deliveries_are_remembered` fails.
- [ ] **Step 5: ADR 0086 / D77** (one decision: a signed delivery is accepted once; delivery id and signed message are remembered; only accepted deliveries; print-now included; `Related: 0074, 0075, 0085`). Commit `feat(kept): a signed delivery is accepted once (1.9.0 P5a, #489)`.

---

### Task 7: The route, part one: gates, test deliveries, guardrail, call log

**Files:**
- Create: `backend/app/api/dependencies/kept_signature.py`, `backend/app/api/routes/kept_label.py`
- Modify: `backend/app/auth/dependencies.py` (`AuthContext.source` gains `"kept-webhook"`; a helper `kept_webhook_context(ip: str) -> AuthContext` with scope `print`, no key id, no printer restriction), `backend/app/api/webhook_call_log.py` (`RECORDED_PATHS["/api/v1/webhook/kept/label"] = _Route("kept/label", "kept", "app.schemas.kept_label:KeptLabelPayload")`, no stored query; the header allow-list gains `kept-event` and `kept-test`), `backend/app/main.py` (router), `backend/tests/unit/api/test_route_auth_coverage_guardrail.py` (`"require_kept_signature"` joins `_RECOGNISED_AUTH_MARKERS`), `backend/tests/unit/test_auth_source_literals.py` if one lists the sources
- Test: `backend/tests/integration/api/test_kept_label_webhook_gates.py`

**Interfaces:**
- Consumes: Tasks 4, 5, 6, 3 (`KeptWebhookSecrets.candidates`, `verify`, `delivery_id_valid`, `KeptLabelPayload`), `read_bounded`, `publish_auth`, `record_call`.
- Produces: `async def require_kept_signature(request: Request) -> VerifiedDelivery` (spec 6.1 steps 1 to 5 in this order: switch off `503 kept_label_disabled`; not JSON `415 json_required`; bounded read of 64 KiB `413 body_too_large`; signature, every refusal `401 invalid_signature` with the finer reason sent to `record_call(reason=...)`; then `publish_auth(request, "kept-webhook", None)`); `@dataclass(frozen=True) class VerifiedDelivery: raw: bytes; body_hash: str; digest: str`; the route `POST /api/v1/webhook/kept/label` returning `KeptLabelAccepted` and documenting the spec 6.1 status table in OpenAPI; this task implements steps 6 to 9 only: `400 delivery_id_invalid`, duplicate check (`find_earlier`), parse and validate (`422 kept_label_invalid`, `422 kept_copies_too_many`), and test deliveries (`200 {"outcome":"test"}` after the signed-message record). Execution of real deliveries is Task 8: until then a non-test delivery that passes every gate answers `501 not_implemented` from a temporary guard that Task 8 removes (the only temporary code).

- [ ] **Step 1: Write the failing tests** with the Task 5 sender: gates: `test_disabled_answers_503_before_anything_else`, `test_non_json_415_before_signature`, `test_body_over_64_kib_413`, `test_every_signature_failure_is_one_401_text` (missing, malformed, wrong secret, stale, no secret configured: identical status, body and headers), `test_signature_failure_reason_in_the_call_log` (five distinct reasons recorded), `test_valid_signature_marks_the_call_authenticated` (the row lands in the authenticated bucket and an unauthenticated flood does not evict it), `test_delivery_id_missing_or_invalid_400`, `test_duplicate_answers_202_with_the_first_ids`, `test_payload_invalid_422_and_copies_422_fixed_texts`; test deliveries: `test_test_delivery_answers_200_and_stores_nothing` (no inbox line, no job, no delivery-id record, one call-log row with outcome `test`), `test_body_decides_not_the_header` (body `false` with `Kept-Test: true` is a real delivery; body `true` without the header is a test), `test_test_delivery_with_bad_signature_401`, `test_test_delivery_signed_message_is_remembered`; guardrail: `test_route_is_registered_as_signature_authenticated` (the guardrail test recognises `require_kept_signature`; the route is not in `_PUBLIC_BY_DESIGN`); `test_authorization_header_in_the_call_is_ignored` and `test_a_refused_call_carrying_authorization_is_not_recorded_but_counted` (the documented pitfall of spec 10).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** The dependency reads the body once and hands the raw bytes on.
- [ ] **Step 4: Run** the file and the guardrail test. PASS. Counter-tests: move the switch check after the signature: `test_disabled_answers_503_before_anything_else` fails; trust `Kept-Test`: `test_body_decides_not_the_header` fails; drop `publish_auth`: `test_valid_signature_marks_the_call_authenticated` fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): label webhook gates and test deliveries (1.9.0 P5a, #489)`.

---

### Task 8: The Kept rule source, execution and ADR 0087

**Files:**
- Create: `backend/app/inbox/kept_execute.py`, `docs/decisions/0087-kept-deliveries-are-routed-by-a-kept-rule-source.md`, `docs/decisions/0088-the-kept-qr-address-is-computed-by-the-server.md`
- Modify: `backend/app/inbox/sources.py` (`RULE_SOURCES["kept"]`; `RuleSource` gains `copies_from_source: bool = False` and an optional `preview: Callable[[Any], RawLabelData | None] | None = None`), `backend/app/inbox/rules.py` and `rule_admin.py` only to expose `copies_from_source` in the `GET /print-rules` view, `backend/app/api/routes/kept_label.py` (removes the Task 7 guard), `backend/app/inbox/layouts.py` (the four Kept content types), `docs/decisions/README.md`, `register.md` (D78, D79)
- Test: `backend/tests/unit/inbox/test_kept_rule_source.py`, `backend/tests/integration/api/test_kept_label_webhook_routing.py`

**Interfaces:**
- Consumes: Task 1 (`prepare`, `combine`, `choose`, `decide`, `RefusalTexts`), Task 2 (`options`), Task 3 (`label_from_payload`, `properties_of`, `copies_for_line`), Task 6 (`remember_accepted`), P3 `add_label_line`/`NewLabelLine`, `to_snapshot`, `InboxLimits`, `write_transaction`, `inbox_summary`/`publish_changed`.
- Produces: `RULE_SOURCES["kept"]` with `display_name="Kept"`, the seven properties of spec 8.5 (`kind` enum `thing|container|place`; `type`, `place_kind`, `location`, `tags`, `params` text; `copies` number), `content_types=("qr_three_lines","qr_two_lines","qr_one_line","qr_only")`, `copies_from_source=True`, no presets, `extract_properties=lambda doc: properties_of(KeptLabelPayload.model_validate(doc))` with the tolerant behaviour of the Grocy source (unreadable input gives only what can be read); `async def process_delivery(request, session, verified: VerifiedDelivery, payload: KeptLabelPayload, *, on_rule) -> DeliveryResult` where `DeliveryResult(outcome, item_ids, job_ids)`; line fields exactly as spec 8.4 (`source_app="kept"`, `item_ref` the folded code, `refreshable=KeptPlugin.is_configured()`, `copies=copies_for_line(payload)`, `origin="webhook"`, `origin_detail="kept"`, `origin_rule_id`, `intended_printer_id`, `cut` `printer_default`); the `print_now` path passes the per-kind label defaults (`orientation`, `layout_preset`) as `PrintOptions` to `accept_deferred_job`, and the page-printer path calls `GrocySheetLabels.accept(..., source="kept", ref=<folded code>)`; the `kept-webhook` principal from Task 7; the refusal texts `kept_label_printer_unavailable` and `kept_label_sheet_type_unavailable`.

- [ ] **Step 1: Write the failing tests.** Source: `test_properties_of_each_kind` (table from the three fixtures), `test_missing_property_never_matches`, `test_kept_source_offers_four_content_types_and_no_presets`, `test_copies_from_source_flag_in_the_print_rules_view`. Routing (fake printers: a QL roll, a PT tape, a sheet printer with a sheet type): `test_thing_to_a_roll_place_to_a_tape_container_to_a_sheet` (three rules, three deliveries, three jobs on the right printers), `test_no_matching_rule_parks_by_the_preset_default`, `test_skip_answers_202_skipped_and_is_remembered`, `test_mixed_decisions_park_one_and_print_one`, `test_copies_come_from_kept_not_from_the_decision` (decision `copies` 3, delivery `copies` 2 gives 2 copies), `test_copies_above_10_refused_and_nothing_stored`, `test_two_identical_container_deliveries_merge_into_one_line_with_added_copies` (clamped at 10), `test_parked_container_labels_fill_one_sheet_from_the_cart` (three parked containers, then the P3 sheet preview places them on one sheet), `test_print_now_container_on_a_roll_uses_across_and_compact` (the stored job payload carries the options of Task 2), `test_refreshable_follows_the_kept_connection` (true with the connection configured, false without), `test_unprintable_target_503_stores_nothing_and_remembers_nothing` (disabled printer, page printer without a sheet type), `test_retry_after_the_503_is_processed_afresh` (the same delivery id prints once the printer is fixed), `test_full_inbox_409_stores_nothing`, `test_nested_contents_route_per_kind` (a place, a container and a thing as three deliveries reach three printers), `test_snapshot_has_no_serial_or_purchase`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** Park path: one write transaction holding the lines and the two records (`remember_accepted`); print-now path: accept the jobs, then record, per Task 6's recorded decision; after the commit publish the inbox event as the Grocy path does.
- [ ] **Step 4: Run.** PASS. Counter-tests: take the decision's copies instead of the delivery's: `test_copies_come_from_kept_not_from_the_decision` fails; remember before the printer check: `test_retry_after_the_503_is_processed_afresh` fails; skip the options: `test_print_now_container_on_a_roll_uses_across_and_compact` fails.
- [ ] **Step 5: ADR 0087 / D78** (one decision: Kept deliveries are routed by the Kept rule source of spec 8.5; label data from the payload through the plugin's pure functions; copies come from the sender; test deliveries never print; content errors answer error statuses and the reason lives in the call log; `Related: 0075, 0081, 0085`). Index row, register row. **ADR 0088 / D79** (one decision: the printed QR address is computed from the configured Kept web address; without it the payload's `label_url` is used only when exactly `/l/<short_code>` on an http(s) host; `Related: 0033, 0081`), index row, register row.
- [ ] **Step 6:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(kept): route Kept deliveries through the rule set (1.9.0 P5a, #489)`.

---

### Task 9: Hub cap, burst order, leak guard and call-log checks

**Files:**
- Modify: `backend/app/api/routes/kept_label.py` (the cap: a `RateLimiter` bucket keyed `"kept-webhook"`, 120 per minute, checked after authentication and before parsing, `429 rate_limit_exceeded` with `Retry-After`), `backend/app/api/webhook_call_log.py` only if a test shows the record misses the Kept route
- Test: `backend/tests/integration/api/test_kept_label_webhook_burst.py`, `backend/tests/integration/api/test_kept_label_webhook_leaks.py`

**Interfaces:**
- Consumes: `app/services/rate_limiter.py: RateLimiter.check_and_consume(key_id, *, limit_per_minute) -> bool`; Tasks 7, 8.

- [ ] **Step 1: Write the failing tests:** burst: `test_a_burst_of_30_print_now_deliveries_is_accepted_and_queued_in_order` (jobs appear in arrival order, every answer within the 5 s budget, the printer not awaited), `test_the_121st_delivery_in_a_minute_is_429_with_retry_after_and_stores_nothing`, `test_unauthenticated_calls_do_not_consume_the_cap` (refused signatures leave the bucket untouched), `test_burst_of_parked_deliveries_stops_at_inbox_full_409`. Leaks: `test_canaries_never_appear_outside_the_declared_projection` (canary strings in secret, signature value, delivery id, name, path, params and `serial` across every outcome: 200 test, 202, 400, 401, 409, 413, 415, 422, 429, 503; captured application logs, response bodies and headers, the settings and secret routes, and the stored call-log row contain none of them except the declared projection fields `name`, `path`, `params` in the authenticated row), `test_call_log_row_has_no_signature_or_secret_header`, `test_authenticated_kept_rows_have_their_own_cap` (2000 authenticated rows kept while an unauthenticated flood is pruned to its 500), `test_kept_calls_are_not_replayable` (the P3 replay refuses route `kept/label` with `replay_not_possible`; recorded as spec gap 5).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** the cap. **Step 4: Run.** PASS. Counter-tests: consume a token before authentication: `test_unauthenticated_calls_do_not_consume_the_cap` fails; log the delivery id in the route: the leak test fails.
- [ ] **Step 5:** commit `test(kept): burst, cap and leak guards for the label webhook (1.9.0 P5a, #489)`.

---

### Task 10: Rule tester: Kept samples and the label a decision would print

**Files:**
- Modify: `backend/app/inbox/rule_tester.py` (answers `label` when the source has a `preview`), `backend/app/api/routes/print_rules.py`, `backend/app/schemas/print_rules.py`, `backend/app/inbox/sources.py` (the Kept `preview`), the P3 call-log "From call log" input reads the stored projection
- Create: `backend/app/inbox/kept_samples.py` (`KEPT_SAMPLES: Mapping[Literal["thing","container","place"], dict]`, the invented bodies derived from the fixture)
- Test: `backend/tests/unit/inbox/test_rule_tester_kept.py`, `backend/tests/integration/api/test_print_rules_test_kept.py`

**Interfaces:**
- Produces: `POST /api/v1/print-rules/test` for integration `kept` accepts `payload` (a raw Kept body, a sample or a stored projection) and answers, additionally, `label: RawLabelData | None` (the label of the winning decision, spec 9.3; `null` when the winner is `skip` or the payload is unreadable); `GET /api/v1/print-rules` lists `samples` per source (`kept`: the three kinds); everything read-only: no line, no job, no call-log row, no idempotency record.

- [ ] **Step 1: Write the failing tests:** `test_tester_runs_a_raw_kept_body_through_extract_properties`, `test_tester_accepts_the_stored_call_log_projection` (the projected declared fields alone yield the same properties as the full body), `test_tester_answers_the_label_of_the_winning_decision`, `test_tester_label_is_null_for_skip`, `test_tester_writes_nothing` (row counts unchanged for lines, jobs, calls, idempotency), `test_tester_is_admin_only`, `test_samples_listed_for_kept_only`, `test_samples_contain_no_real_data` (the leak-check patterns find nothing).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the unchanged P3 tester tests. PASS. Counter-test: let the tester call `process_delivery`; `test_tester_writes_nothing` fails.
- [ ] **Step 5:** regenerate `schema.gen.ts` and `website/openapi/labelyard.json`; commit `feat(rules): Kept samples and label preview in the rule tester (1.9.0 P5a, #489)`.

---

### Task 11: Frontend foundation: the webhook API client, secret generator, tab entry

**Files:**
- Create: `frontend/src/features/settings/integrations/keptWebhook.ts` (TanStack Query hooks), `frontend/src/features/settings/integrations/keptSecret.ts`
- Modify: `frontend/src/features/settings/integrations/tabs.ts` (`TabId` gains `"webhook"`; `kept: [CONNECTION, WEBHOOK]` with label `msg\`Label webhook\``, stable id `webhook`), `frontend/src/api/schema.gen.ts`
- Test: `frontend/src/features/settings/integrations/keptWebhook.test.tsx`, `keptSecret.test.ts`

**Interfaces:**
- Produces: `generateWebhookSecret(): string` (64 lowercase hex from `crypto.getRandomValues`, 32 random bytes); `useKeptWebhook()` (GET), `useSetKeptWebhookEnabled()`, `useSetKeptWebhookSecret()` (PUT, never retains the secret in the query cache, `gcTime: 0` for the mutation), `useRemoveKeptWebhookSecret()`, `useDropPreviousSecret()`; the tab registry serves `/settings/integrations/kept/webhook` and the first tab of `kept` stays `connection`.

- [ ] **Step 1: Write the failing tests:** `generateWebhookSecret returns 64 hex characters and never repeats`, `generateWebhookSecret uses getRandomValues and not Math.random`, `the secret mutation does not keep the secret in the query cache`, `useKeptWebhook maps the answer` (`fingerprint`, `previous_valid_until`, `secret_set`), `kept lists the tabs connection and webhook and opens on connection`, `an unknown tab of kept redirects to connection`.
- [ ] **Step 2: Run** `pnpm vitest run <files>`. FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: use `Math.random`; the second secret test fails. **Step 5:** `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): Kept webhook client and tab entry (1.9.0 P5a, #489)`.

---

### Task 12: Kept settings tab "Label webhook" and the secret dialog (P5a-1, P5a-2)

**Files:**
- Create: `frontend/src/features/settings/integrations/KeptWebhookTab.tsx`, `KeptSecretDialog.tsx`
- Modify: `frontend/src/features/settings/integrations/tabs.ts` (component wiring), `frontend/src/i18n/locales/{en,de}/messages.po`
- Test: `frontend/src/features/settings/integrations/KeptWebhookTab.test.tsx`, `KeptSecretDialog.test.tsx`, `frontend/e2e/kept-webhook.spec.ts`

**Interfaces:**
- Consumes: Task 11, the P3 default-decision block and call-log "last calls" components used by the Grocy labels tab (reused, not copied), the Kept fake of P4 Task 20 on `backend/tests/e2e_app.py` extended with a control route `POST /__e2e/kept-delivery` that posts a signed delivery to the app itself using the current secret.
- Produces: states of mockup P5a-1 (`none`, `ok`, `rotated`, German) and P5a-2 (`generate`, `copied`, `copy-failed`, `rotate-confirm`, `rotate-shown`, `error`). Behaviour decided: the browser generates the secret, **saves it first**, and only then shows it once with **Copy** and the tick "I copied the secret" gating **Done**; a failed save shows an error and **no secret** (view `error`); a refused clipboard (plain http) shows the secret selectable with the reason (`copy-failed`); closing without copying is allowed (the secret is saved; rotating gives a new one); rotation asks first and says the old secret stays valid for 60 minutes; the switch is disabled until a secret exists; the three setup reminders (leave **Header name** empty, **Allow private addresses** in Kept, clocks in sync) are always visible; examples replace preset rules.

- [ ] **Step 1: Load the design skills; open the four P5a mockup pages and their `390x500` shots.**
- [ ] **Step 2: Write the failing tests:** `the tab shows the address and copies it`, `the switch is disabled until a secret exists`, `generate and set secret saves before it shows the secret`, `a failed save shows the error and no secret`, `copy failure shows the secret selectable with the reason`, `done stays disabled until the copied tick is set`, `rotate asks first and names the 60 minute overlap`, `the rotated state shows the previous secret countdown and remove previous`, `remove secret also switches the webhook off`, `the secret never appears in the page after the dialog closes, the query cache or the DOM`, `the three setup reminders are always visible`, `the German strings fit the layout` (snapshot of long labels), `the default decision block and the last five calls are the shared components`, `the dialog is a bottom sheet at 390 px with Done in view when the keyboard is open` (e2e on the `390x500` viewport), e2e `a signed delivery posted by the control route appears as the last call and in the cart after the webhook is enabled` .
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement** to the mockups. **Step 5: Run** unit and e2e files; screenshots at 1280 and 390 px, light and dark. PASS. Counter-test: render the secret from query data after close; the cache/DOM test fails.
- [ ] **Step 6:** `pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`, `pnpm lint`, `pnpm typecheck`; commit `feat(frontend): Kept label webhook settings and secret dialog (1.9.0 P5a, #489)`.

---

### Task 13: Rule editor and tester with the Kept source (P5a-3a, P5a-3b)

**Files:**
- Modify: `frontend/src/features/settings/rules/RuleEditor.tsx` (when the source reports `copies_from_source`, the copies stepper is replaced by the read-only box "As chosen in Kept"; decisions are saved with `copies: 1`), `RuleTester.tsx` (sample picker from the source's `samples`, paste mode, recorded test webhooks from the call log, the winning decision's `label` rendered with the existing render-preview client), the rule list group name, `frontend/src/i18n/locales/{en,de}/messages.po`
- Test: `frontend/src/features/settings/rules/RuleEditor.kept.test.tsx`, `RuleTester.kept.test.tsx`, `frontend/e2e/kept-rules.spec.ts`

**Interfaces:**
- Consumes: Task 10 (`label`, `samples`), P3's rule components, the `copies_from_source` flag of Task 8.

- [ ] **Step 1: Load the design skills; open P5a-3a and P5a-3b (`editor`, `properties`, `sample`, `paste`, `log`).**
- [ ] **Step 2: Write the failing tests:** `the Kept editor lists the seven properties with their operators`, `copies is a read-only note for Kept and a stepper for Grocy`, `a Kept decision saves copies as one`, `the tester offers a sample for each kind`, `the tester renders the label of the winning decision without printing`, `a recorded test webhook can be chosen as input`, `the preview is drawn at the routed medium's proportions`, e2e `a rule for containers sends the sample to the sheet printer and the tester says so` (keyboard-open shot for the editor).
- [ ] **Step 3: Run.** FAIL. **Step 4: Implement.** **Step 5: Run.** PASS; screenshots. **Step 6:** i18n, lint, typecheck; commit `feat(frontend): rule editor and tester for Kept (1.9.0 P5a, #489)`.

---

### Task 14: End-to-end with the signing sender, and the leak and hostile-input sweep

**Files:**
- Create: `frontend/e2e/helpers/keptSender.ts` (signs with Node `crypto` exactly as `tests/helpers/kept_sender.py`), `backend/tests/e2e/test_kept_label_end_to_end.py`
- Test: those files

**Interfaces:**
- Consumes: everything above on the e2e app with fake printers.

- [ ] **Step 1: Write the failing tests:** `test_signed_thing_delivery_prints_on_the_roll_and_a_second_device_sees_a_parked_container` (two sessions), `test_three_container_deliveries_then_one_sheet_run_from_the_cart`, `test_rotation_keeps_the_old_secret_valid_for_an_hour_then_refuses_it` (clock control), `test_test_webhook_sample_prints_nothing_and_appears_in_the_call_log`, `test_hostile_text_is_inert` (a name with markup, control characters and 10 000 characters reaches the cart, the call log view and the rendered label as text only; the cart line, call log and tester never inject it as HTML; the label text is bounded), `test_the_node_and_python_senders_agree` (the same body, secret and `t` give the same header from both helpers).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement the helpers and fakes only.** **Step 4: Run.** PASS. Counter-test: let the Node helper sign the re-serialised body; the agreement test fails.
- [ ] **Step 5:** commit `test(kept): end-to-end label webhook with a signing sender (1.9.0 P5a, #489)`.

---

### Task 15: Ship gate: whole-branch review and the external bot gate

**Files:**
- Modify: whatever the reviews find; `docs/superpowers/plans/2026-12-15-p5a-kept-webhook.md` only to tick this plan's boxes
- Create: the audit brief inside the PR description, not a file

- [ ] **Step 1:** whole-branch review on the most capable model with the repository and the four lenses of the code-review rules: Taint (can the secret, a signature, a delivery id or a body field reach a log, an answer or the call log beyond the declared projection), Outcome (run the route against the three fixtures and the real-shaped test body, compare printed output with the plugin's), unchanged dependencies (the Grocy route after the executor extraction, `accept_deferred_job` for every other caller, the call-log middleware, `AuthContext.source` consumers), Runtime/temporal (record-after-effect ordering, the rotation window, clock skew, the cap). Add the self-check: grep every newly referenced name, route, setting key and error code for a definition.
- [ ] **Step 2:** open the PR into `milestone/1.9.0` (title `feat(kept): receive Kept label webhooks (1.9.0 P5a, #489)`, description with `Closes #489`, the Decision section, the list of ADRs 0085 to 0088); wait for CI with `wait-pr.sh --request-codex`; address every Codex and Copilot finding in a fix round (Minor too), re-request after each fix.
- [ ] **Step 3:** write the audit brief for the 1.9.0 release audit in the PR description: target spec 10 (forged and replayed requests, the call log's `Authorization` blind spot, secret handling, hostile text, the rate cap, the executor extraction).
- [ ] **Step 4:** the builder rebases only on request; after any rebase re-run Tasks 7 to 9 tests (a rebase makes review results stale). Merge only on green CI, resolved findings and the maintainer's go.

---

### Task 16: Release candidate recipe check and documentation (en, de)

**Files:**
- Modify: `website/src/content/docs/integrations/kept.md` and `website/src/content/docs/de/integrations/kept.md` (new section "Receive labels from Kept": the address, **Label webhook** tab, secret and rotation, the three reminders, the `401`/`503`/`422` meanings and where the reason lives, three example rules for roll, tape and sheet, copies from Kept), `website/src/content/docs/integrations/webhooks.md` and `de/…` (the Kept route in the list), `backend/app/integrations/kept/README.md`, `README.md` (one line under integrations), `docs/learnings/print-feasibility.md` (after the operator's hardware report)
- Test: the website build check (`pnpm -C website build` and `check:openapi`), the docs leak check

- [ ] **Step 1: Docs (en, de).** Write the sections above from spec sections 6, 7, 10 and 15, in the style of the Grocy page; every code and header name exactly as in the spec; no real host. Document that Kept's **Header name** is ignored and must stay empty, that **Allow private addresses** is a Kept admin switch with instance-wide effect, and that `copies` above 10 is refused.
- [ ] **Step 2: RC recipe check.** On a 1.9.0 release candidate that contains P5a, run spec section 15 against the operator's Kept 1.14.15: (1) enable and set the secret, (2) Kept **Test webhook** answers `200` and the log shows `kept/label`, outcome `test`, nothing in the cart, (3) a real container label parks in the cart, (4) the three rules print a thing on the QL roll, a place on the P-touch and a container on a sheet, (5) a repeated Kept print API call with the same `Idempotency-Key` prints once, (6) rotation with the overlap. Record each result and the exact status Kept showed; if a step differs from the recipe, fix the recipe in the docs and the spec in the same commit. The builder asks the operator for the hardware prints and the status screenshots; nothing is claimed that was not observed.
- [ ] **Step 3: Closing.** Tick every box of #489, comment the result with links (PR, docs, ADRs), move nothing to #543 that was not already listed there, and close #489 only after Step 2 passed and `gh issue view 489 ... scan("- \\[ \\]")` is 0. Add the operator's print results to `docs/learnings/print-feasibility.md` (made-up names, size, result).
- [ ] **Step 4:** `pnpm -C website build`, the leak check; commit `docs(kept): receive Kept labels, setup and recipe (1.9.0 P5a, #489)`.

---

## Self-review notes (not tasks)

- **Spec coverage:** 6.1 route and statuses (Tasks 7, 8, 9); 6.2 signature (5); 6.3 once only (6, with the print-now ordering amendment); 6.4 executor and principal (1, 7, 8); 6.5 secret lifecycle (4, 11, 12); 7 test probe (7); 8.1 schema (3); 8.2 label data (3); 8.3 QR (3); 8.4 line fields and 8.5 rule source (8); 8.6 printer classes and bursts (8, 9); 9 settings, API, tester (4, 10); 10 security (5, 7, 9, 14, 15); 11 no migration (Global Constraints); 12 follow-up (#543, none built); 13 tests (spread, with Review Focus pinned); 14 UI (11 to 13); 15 recipe (16); 16 ADRs (3, 5, 6, 8).
- **Spec gaps found while planning** (each handled in a task or reported): (1) `accept_deferred_job` takes no print options, so the P4 across/compact defaults would not reach a webhook print: Task 2. (2) Spec 6.3's "same transaction" cannot hold for print-now (jobs live in another store): amended in Task 6. (3) The settings store has no datetime kind: epoch int in Task 4. (4) `AuthContext.source` is a closed literal without `kept-webhook`: Task 7. (5) P3's replay is Grocy-only, so Kept calls are not replayable: Task 9 test, no spec text. (6) The mockup saves the secret before showing it, the spec showed it before saving: the mockup is followed (Task 12). (7) The deferred sheet module is Grocy-hardcoded: Task 1 adds `source`. (8) The generic settings route would let an admin write the managed secret keys around the rotation rules: Task 4. (9) The spec puts the security audit at the ship gate; the operator rule (P4 plan) runs it once at the 1.9.0 release: Task 15 prepares the brief only.
- **Counter-tests** name the layer that fires (distinct reason, code or test), per the package convention.
