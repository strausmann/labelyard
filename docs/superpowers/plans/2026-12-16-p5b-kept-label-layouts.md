<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P5b Kept Label Layouts per Medium Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Print Kept labels in six styles (five new ones and Classic, the rc.2 label, Task 8b), each side by side (QR left) or stacked (QR above), with the variant chosen automatically for the roll, tape or sheet cell and the direction chosen by the person, the code grouped like Kept, the QR holding the bare short code on 9 and 6 mm tape, and the print inbox select and the rule editor offering the styles instead of the generic layouts for Kept.

**Architecture:** A pure table in `backend/app/integrations/kept/styles.py` maps (style, direction, kind, medium) to one variant with a fixed fallback; the direction is the existing `LabelOrientation` (`across` stacked, `along` side by side). A new content type `kept_label` carries the item's facts (`KeptFacts`); a renderer package `backend/app/services/kept_label/` draws the variant at render time, when the medium is known (the spool-label pattern). The settings default per kind becomes a style plus a direction (migrated, with the stored rules and defaults of source `kept`), the inbox gets a `kept_style` layout kind, and the select of a Kept line and the rule editor offer the styles and the direction instead of the generic list.

**Tech Stack:** FastAPI, pydantic, Pillow, `qrcode`, Alembic, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-p5b-kept-label-layouts-design.md` (approved 2026-12-16, with the mockups and the stacked addendum `ce06e65d`). "Spec 5.2" means its section 5.2. **Mockups:** `docs/designs/1.9.0/p5b-01-kept-label-layouts.html` (PR #550); the stacked addendum is Task 1; P5b-2 to P5b-5 are made in Task 14. **Issue:** [#551](https://github.com/strausmann/labelyard/issues/551). **Builds on:** P4 Kept part (`c7e8ba8f`) and P5a (`1033543b`), both on `milestone/1.9.0`. **Revised 2026-12-16** after the foreign plan review (`PREFLIGHT-P5B`): print paths, PT band, carried facts, web address per tape, task order; the spec was corrected where it was factually wrong (14 dots/module, QL 102, the turned cell, the plain label).

## Global Constraints

- Branch `feat/1.9.0-p5b` off `milestone/1.9.0`; PR targets `milestone/1.9.0`. Spec and plan stay on `docs/1.9.0-kept-layout-mockups` (PR #550) until it merges.
- Decision labels: ADRs, register rows and code comments cite only public register labels, **D80 to D82** for P5b. A code comment cites a label only in a commit whose register row exists (`test_every_code_label_is_registered`).
- ADR numbers **0089 / D80** (style and direction per kind, variant per medium; Task 12), **0090 / D81** (QR content per medium, supersedes 0088; Task 11), **0091 / D82** (full place path; Task 3). Free on 2026-12-16; re-check `docs/decisions/`, the README index and open PRs before each (P4 holds 0079, 0080, 0082 to 0084 in reserve). Owner side writes each ADR inside its task from `docs/decisions/_template.md`: English, one decision, about one screen, only `Supersedes`/`Related`; index row and `register.md` row; guards `tests/unit/test_adr_index.py`, `tests/unit/test_decision_register.py`. ADR 0088's text is never edited: only its header (`Superseded by 0090`) and its index and register status.
- Print rules from `docs/learnings/print-feasibility.md` are hard: at least 1 whole dot per QR module (2 where the spec table says so), smallest text 2.5 mm em, fonts as named there; no full-address QR on 9, 6 or 3.5 mm tape (Spec 5.2).
- Values copied from the spec: Kept grouping 3 + 3 (`K7D-2QX`, printed with the ASCII hyphen in every font: U+2011 has no glyph in Plex Mono or Atkinson, Spec 6); QR version 1 holds the 6-character code; `LINE_MAX` 60, `PATH_MAX` 12, `TEXT_MAX` 200 unchanged; cell thresholds of Spec 5.4 (25 mm, 21 mm, 10 mm, 70 x 36, 60 x 80); direction `along` = side by side (QR left), `across` = stacked (QR above), the existing `LabelOrientation`, no size choice; across on tape only on 24 and 18 mm; length caps: along 200 mm; across 50 mm for every other content type, **200 mm for `kept_label`** (B10: a stacked Kept label is never shrunk to fit).
- Every review finding (Critical, Important AND Minor) is fixed in the fix round of its task; no collect or triage issues. Tick every box of #551 as soon as it is done; 0 open before closing: `gh issue view 551 --repo strausmann/labelyard --json body -q '[.body|scan("- \\[ \\]")]|length'`.
- Locally only lint, format, type check, the changed or new test files and counter-tests; the full suite runs in CI. New code carries its own tests (Codecov patch coverage); no whitelist entries.
- Every new file starts with the SPDX header of its neighbours; English prose; app strings get `de` and `en` (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`).
- Commit author `projects@strausmann.ch`; no Claude trailers; Conventional Commits with `(1.9.0 P5b, #551)`; explicit paths, never `git add -A`; read `git status --short` before every commit; never add files under `.superpowers`.
- No real data: invented names and codes only (the mockup's), hosts `*.example.invalid`. Run `sh docs/designs/1.9.0/src/leakcheck.sh` on docs.
- After every API change regenerate `frontend/src/api/schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`) and commit both with the task.
- Each regression test runs once against the unfixed code (counter-test); the commit body names the layer that fired.
- Render tests decode the QR from the rendered bitmap and compare with the expected payload; they never compare pixels to a golden image of a font.
- UI tasks load `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native` first, abnahme with `impeccable:impeccable`; every field is checked with the on-screen keyboard open on a 390 px short viewport. UI tasks start only after the P5b-2 to P5b-5 mockups are approved (D25).
- **Print paths (one list, every task that touches printing checks it):** `PrintService._submit_label` (`print_service.py:424`, resolves the layout **before** the label data exists), `_complete_deferred` (`:626`, webhook), `submit_batch_job` (`:831`, one orientation flag per batch, the `others` / `SpoolLabelOnlyTapeError` refusal at `:835`), `LayoutEngine.render` (`layout_engine.py:94`, `_lookup_geometry` runs before any dispatch and refuses QL 29 because `TAPE_GEOMETRY` has only 4, 6, 9, 12, 18, 24, 62 and 102), `render_check.validate_layout` and the per-item verdict (`render_check.py:77`, `:169`), the sheet pipeline (`sheets/print_service.py:540`, `cell_render.RasterCellRenderer.render`, `cell_label.py`, `reservation.py`), retry and "Print again" (`api/routes/jobs.py:699`, `:801`, which read `content_type` and `label_data` from the stored payload).
- **One rule: the layout wins over the facts.** `KeptFacts.style` and `.orientation` are the defaults when the facts were built; a `kept_style` layout of a line or a decision replaces them before `resolve_variant`, on every path above, through one function `apply_kept_layout(facts, layout, defaults)` (Task 4). `snapshot_hash` ignores `kept`.
- **Direction rules:** the Tower resolves to `across` also with Automatic (Spec 5.5), on QL 62, QL 29 and PT 24 and 18; QL 102 and the other roll widths keep the P4 label (Spec 5.2); the Kept variants use `ql_layout.build_box_qr` and `spool_label.draw.build_bare_qr` for the QR, never `LayoutEngine._build_qr_image` (it resizes with NEAREST and breaks whole-dot modules). An invented address of 37 characters (`https://kept.example.invalid/l/K7D2QX`) is QR version 3, the bare code `K7D2QX` version 1; an address too long for the variant's box is refused (`QrPayloadTooLongError`), never shrunk.
- Migration tests live in `backend/tests/integration/test_migration_<rev>.py` and use `tests/helpers/db_1_7_1` (`migrate`, `build_db_1_7_1`); the head at the time of writing is `20261213i4`.
- The 6-phase security audit runs once at the 1.9.0 release, with this package's renderer input handling on its list.

## Review Focus

1. A name of one very long word, 10 000 characters, control characters, an emoji and a right-to-left name on every variant, side by side and stacked: the QR never shrinks, an address too long for its box is refused, nothing is drawn outside the printable area, the label still prints (Tasks 5 to 9).
2. A thing outside any place (path `[location, "Unplaced"]`), a place with an empty path, a container without brand and model: fewer lines, no empty bar, no "In" prefix (Tasks 3, 5 to 9).
3. A Kept label on 9 or 6 mm tape with **no web address configured** prints with the bare code; the same label on 12 mm tape answers `web_address_required` **before** the webhook reserves anything; a tape changed after accepting fails the deferred job with the same code (Task 11).
4. A stored layout the new code does not know: an old line with `{"kind": "content_type", ...}`, a `kept_style` with an unknown style or direction, an unknown medium width: the old layout prints as stored, the unknown value is refused with 422, QL 102 and other roll widths print the P4 label (Tasks 4, 10, 13).
5. Across asked on 12 mm tape, on QL 29 with a style other than Tower, on a cell turned too small; the Tower asked with Automatic: the resolution of Spec 5.5, the variant, the direction note and the reason reach every answer and the UI (Tasks 2, 8, 9, 10, 13, 16).
6. A rule, a default and a parked line created before the migration: the rules and the default print **byte-identical to rc.2** in the Classic style (M11), the parked line prints as it was created and shows "Previous layout" (Tasks 12, 13, 16).
7. A batch of a side-by-side and a stacked Kept label, a Kept label next to a generic one, a Kept label on QL 29 in a batch, "Print again" and a retry after a restart: each prints in its own direction, the facts and the final direction come from the stored payload (Task 10).
8. The stacked tape label as the printer takes it: a band whose height equals the pins, the turn pinned by a test and confirmed by the hardware print (Tasks 8, 18).

---

### Task 1: Mockup addendum: the stacked form of each style (docs only) (done: `ce06e65d`, approved 2026-12-16)

**Files:**
- Modify: `docs/designs/1.9.0/p5b-01-kept-label-layouts.html` (a new view `stacked`), `docs/designs/1.9.0/src/pages/p5b-01.mjs`, `docs/designs/1.9.0/src/p5blib.mjs` (stacked helpers), `docs/designs/1.9.0/README.md`
- Create: `docs/designs/1.9.0/png/p5b-01-kept-label-layouts-stacked-1280-light.png`

- [x] **Step 1:** Add the view `stacked` to the page: one stacked example per style (Kept style, Name first, Headline, Kind bar, Tower), thing, container and place, on **QL 62 across** (62 mm wide, length follows the content, 12 dots/module for the QR on top as the Tower) and on **PT 24 mm** (128 dots across the tape, QR 4 dots/module across, content below, length follows the content), each with the QR module size, smallest text and verdict line the page already prints, using the arrangement table of Spec 5.2. Mark the status Calculated; add a note that the stacked forms of 18 mm tape and QL 29 follow the same drawing (QL 29 only for the Tower).
- [x] **Step 2:** Rebuild and shoot (`node ../docs/designs/1.9.0/src/build.mjs`, `shoot.mjs`, `python3 -I ../docs/designs/1.9.0/src/quantize.py`), `sh docs/designs/1.9.0/src/leakcheck.sh`.
- [x] **Step 3:** Commit `docs(design): stacked Kept label forms per style on QL 62 and PT 24 (1.9.0 P5b, #551)`; approved together with the spec on 2026-12-16; the stacked renderers (Tasks 7 and 8) no longer wait.

---

### Task 2: The style table and `resolve_variant` (pure)

**Files:**
- Create: `backend/app/integrations/kept/styles.py`, `backend/tests/unit/integrations/test_kept_styles.py`
- Modify: `backend/app/integrations/kept/codes.py` (docstring pointer to Kept's `printedCode`, Spec 6; `printed_code` at `codes.py:102` is the one code function, there is no second `shown_code`)

**Interfaces:**
- Produces: `class KeptStyle(StrEnum)`: `KEPT="kept"`, `NAME_FIRST="name_first"`, `HEADLINE="headline"`, `KIND_BAR="kind_bar"`, `TOWER="tower"`; `@dataclass(frozen=True) class Medium`: `kind: Literal["ql","pt","cell"]`, `width_mm: int | None`, `cell_w_hmm: int | None`, `cell_h_hmm: int | None` (the **cell**, Spec 5.4; Task 9 adds the inset back to the renderer's content box); `@dataclass(frozen=True) class Variant`: `id: str`, `style: KeptStyle`, `direction: LabelOrientation`, `arrangement: Literal["side_by_side","stacked"]`, `lines: int`, `qr: Literal["address","short_code","none"]`, `fallback_from: KeptStyle | None`, `direction_note: str | None`; `def resolve_variant(style: KeptStyle, direction: LabelOrientation | None, kind: Kind, medium: Medium) -> Variant`; `def effective_direction(style: KeptStyle, direction: LabelOrientation | None, medium: Medium) -> LabelOrientation` (Automatic: QL 62 across, everything else along, **except the Tower, which is across on a roll or tape** where it has a form: QL 62, QL 29, PT 24 and 18; **on a sheet cell the stacked arrangement is not a rotation**: Automatic and `along` leave the cell as it is, so the Tower draws unturned in a portrait cell, and only an explicit `across` turns the cell, Spec 5.4; `Variant.cell_turned: bool` says which); `def available_directions(style: KeptStyle, medium: Medium) -> dict[LabelOrientation, str | None]` (reason key where unavailable); `def has_kept_variants(medium: Medium) -> bool` (true for QL 62, QL 29, every PT width and cells; false for QL 102, 38, 50, 54, which keep the P4 label); `class VariantUnavailable(ValueError)`.
- Consumes: `Kind` from `lines.py`, `LabelOrientation` from `schemas/label_layout.py`, `printed_code` for the code line.

- [ ] **Step 1: Write the failing tests.** `test_every_medium_resolves_for_every_style_direction_and_kind` (grid: QL 62, 29, PT 24, 18, 12, 9, 6, 4 (3.5 mm), cells 70 x 36, 66.7 x 25.4, 45.7 x 25.4, 38.1 x 21.2, 25.4 x 10, 63.5 x 88.9; never raises), `test_the_rows_of_spec_5_2_are_pinned_by_id`, `test_a_style_without_a_form_falls_back_inside_the_direction` (Tower on QL 62 along gives `kept_large` with `fallback_from == KeptStyle.TOWER`; Name first on QL 62 across gives `headline`; Kind bar on QL 29 along gives `kept_ql29`), `test_a_direction_without_any_variant_uses_the_other_direction_and_says_so` (across on 12 mm tape gives the along variant and a `direction_note`), `test_tower_is_across_also_with_automatic_on_rolls_and_tape` (`resolve_variant(TOWER, None, ...)` gives a stacked `tower*` variant on QL 62, QL 29, PT 24, PT 18; on PT 12 it falls back to the Kept style, side by side, with `fallback_from == TOWER`), `test_automatic_on_ql_62_is_the_approved_compact_label` (`kept_compact`), `test_ql_102_and_other_roll_widths_have_no_kept_variants` (`has_kept_variants` false), `test_qr_content_follows_the_tape_width` (`short_code` on 9 and 6, `address` on 12 and up, QL and cells, `none` on 3.5 and `text_only_9`), `test_available_directions_name_the_reason`, `test_cell_thresholds_are_cell_sizes` (three lines from 25 mm, two from 21, QR and code from 10; below 10 raises `VariantUnavailable`), `test_across_in_a_70x36_cell_gives_qr_and_code_and_the_tower_falls_back` (the turned canvas is 36 x 70: the Kept style resolves to `qr_and_code`, the Tower to the Kept style with `fallback_from`), `test_automatic_tower_in_a_63_5_x_88_9_cell_draws_tower_cell_unturned` (`direction=None`: `tower_cell`, `cell_turned` false; `along` the same), `test_explicit_across_in_the_same_cell_turns_it_and_the_tower_falls_back` (the canvas is 88.9 x 63.5, below the Tower's 60 x 80 as a portrait, so the Kept style draws turned with `fallback_from == TOWER`, `cell_turned` true), `test_across_in_a_portrait_cell_turns_a_side_by_side_label`, `test_printed_code_groups_three_and_three_like_kept_and_never_uses_u2011` (`printed_code("K7D2QX") == "K7D-2QX"`), `test_no_variant_breaks_the_print_rules`.
- [ ] **Step 2: Run** `cd backend && pytest tests/unit/integrations/test_kept_styles.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `styles.py` with the table as module-level data (one tuple per row of Spec 5.2) and the fallback of Spec 5.3 (requested style, neighbour, `kept`, `name_first`, `tower`, plain; then the other direction).
- [ ] **Step 4: Run** the file. Expected: PASS. Counter-tests: remove the neighbour step: the Name-first-on-QL-62 test fails; return `address` on 9 mm: the QR-content test fails; make Automatic ignore the Tower: the Tower-automatic test fails.
- [ ] **Step 5: Commit** `feat(kept): the style table and the automatic variant choice (1.9.0 P5b, #551)`.

---

### Task 3: The full place path and the lines (M5) and ADR 0091

**Files:**
- Modify: `backend/app/integrations/kept/lines.py` (`thing_lines`: line 2 is the joined path; `_SECOND_LINE_SOURCE["thing"]` at `:195-199` becomes `place_path`; `in_place` is removed), `backend/app/integrations/kept/label.py` (`kept_lines` passes the steps), `docs/decisions/0091-a-kept-label-shows-the-full-place-path.md`, `docs/decisions/README.md`, `docs/decisions/register.md`
- Modify tests that expect `In <step>` or `in_place`: `backend/tests/unit/integrations/test_kept_lines.py`, `test_kept_label.py`, `test_kept_label_builder.py`, `test_kept_plugin.py`, `backend/tests/integration/api/test_kept_inbox_sheet.py:94,118`, `backend/tests/integration/api/test_kept_label_routes.py:276`, `frontend/src/features/lookup/keptDefaults.test.tsx:50,203`, and the sources words in `frontend/src/features/lookup/LabelSources.tsx` (the source name `in_place` becomes `place_path`)
- Create: `backend/app/integrations/kept/path.py` with `def fit_path(steps: Sequence[str], measure: Callable[[str], int], max_width: int, *, last_steps: int | None = None) -> str`
- Test: `backend/tests/unit/integrations/test_kept_path.py`

**Interfaces:**
- Produces: `fit_path(...)` cuts at the **front** with `…` so the last steps stay (`UG › Büro › Regal 2 › Fach 3` becomes `… › Regal 2 › Fach 3`); `last_steps=2` keeps only the last two steps first (Spec 7, B4).

- [ ] **Step 1: Write the failing tests.** `test_a_thing_label_shows_the_full_path_without_the_location` (`["Home", "UG", "Büro"]` gives `UG › Büro`), `test_a_thing_outside_any_place_has_two_lines`, `test_the_in_prefix_is_gone`, `test_fit_path_cuts_at_the_front_and_keeps_the_last_steps`, `test_fit_path_last_two_steps`, `test_fit_path_never_returns_more_than_max_width` (fake measure), `test_a_single_step_longer_than_the_line_is_cut_inside_the_step`.
- [ ] **Step 2: Run** the files named above. Expected: FAIL.
- [ ] **Step 3: Implement** `fit_path` and the `thing_lines` change; update the old expectations to the new form (replaced, not deleted).
- [ ] **Step 4: Run.** PASS. Counter-test: restore the `In ` prefix: the first new test fails.
- [ ] **Step 5: ADR 0091 / D82** (owner side, the same commit): the full place path is the thing line, Kept's form; supersedes the P4 rule "In <last step>" (approved mockup p4-06 for things). Index and register rows.
- [ ] **Step 6: Commit** `feat(kept): a thing label shows the full place path (1.9.0 P5b, #551)`.

---

### Task 4: The `kept_label` content type, `KeptFacts`, and carrying them through every copy

**Files:**
- Modify: `backend/app/schemas/content_type.py` (`ContentType.KEPT_LABEL = "kept_label"`; `is_kept_label`; **the exhaustive `match` in `spool_kind` at `:94`**), `backend/app/schemas/label_data.py` (`KeptFacts`, optional `kept` on `LabelData`; `LabelDefaults.style` arrives in Task 12 with its setting, not here), `backend/app/schemas/print_request.py` (`RawLabelData.kept`), `backend/app/services/layout_engine.py` (`REQUIRED_FIELDS[KEPT_LABEL] = ("kept",)`; a placeholder case in the `match` at `:123` so mypy passes, the real dispatch is Task 5), `backend/app/services/ql_layout.py` (`_fields` at `:446`, the same), `backend/app/integrations/kept/label.py`, `backend/app/integrations/kept/plugin.py`
- **Every copy of a `RawLabelData` into a `LabelData` keeps `kept`:** `backend/app/services/print_service.py:512-519` (`accept_deferred_job`) and `:762-769` (`_resolve_label_data`), `backend/app/inbox/snapshot.py` `to_snapshot` (`:60`, clip: validate and bound `kept`) and `snapshot_to_label` (`:104-112`), `snapshot_to_sheet_data`, `backend/app/sheets/print_service.py:540-548` (`raw_label`), and the sheet `RawLabelData` of `snapshot_to_sheet_data`; `backend/app/sheets/cell_label.py` and `reservation.py` read the stored `label_data` dict and revalidate it with `LabelData.model_validate`, so `kept` round-trips (test below)
- Modify: `backend/app/inbox/snapshot.py` `snapshot_hash` (`:99`): the hash ignores `kept` (decided: identical items still merge across the upgrade and hashes stored before it stay valid; no migration of hashes)
- Test: `backend/tests/unit/integrations/test_kept_label_facts.py`, `backend/tests/unit/schemas/test_kept_label_content_type.py`, `backend/tests/unit/inbox/test_snapshot_kept.py`, `backend/tests/unit/sheets/test_kept_data_path.py`

**Interfaces:**
- Produces: `class KeptFacts(BaseModel)` frozen, `extra="forbid"`: `kind: Literal["container","place","thing"]`, `code: str` (6 characters, validated by `fold_short_code`), `name: str` (at most `LINE_MAX`), `place_path: tuple[str, ...]` (at most `PATH_MAX` steps, **each step at most `LINE_MAX` characters and the joined path at most `TEXT_MAX`, cut with `…` by a validator: the sheet cell label is capped at `CELL_LABEL_MAX_BYTES` = 4096 as compact JSON, `sheets/cell_label.py:37,91`**), `brand_model: str | None`, `style: KeptStyle`, `orientation: LabelOrientation | None`; `def build_kept_facts(kind, *, name, brand, model, place_path, code, style, orientation) -> KeptFacts`; `def apply_kept_layout(facts: KeptFacts, layout: Mapping[str, Any] | None, defaults: tuple[KeptStyle, LabelOrientation | None]) -> KeptFacts` (**the one rule**: a `kept_style` layout replaces style and orientation, else the kind's defaults at print time; unknown layouts leave the facts alone); `build_kept_label(kind, lines, *, qr_payload, kept: KeptFacts | None = None)` stays for the generic types and parked legacy lines (B8).
- Consumes: `KeptStyle` (Task 2), `place_path_of`, `container_lines` cleaning (Task 3).

- [ ] **Step 1: Write the failing tests.** `test_facts_of_the_three_kinds_equal_the_lookup_and_the_webhook`, `test_container_facts_clean_the_brand_and_model_like_p4`, `test_facts_refuse_a_bad_code_and_unknown_fields`, `test_a_name_is_bounded_and_stripped_of_control_characters`, `test_the_worst_case_facts_fit_the_cell_label_cap` (12 steps of 60 multi-byte characters, a 60-character multi-byte name, a long brand and model: the compact JSON of a stored cell label stays within `CELL_LABEL_MAX_BYTES`, and a hostile longer path is cut, not refused), `test_kept_label_requires_the_facts_and_not_a_qr_payload` (`REQUIRED_FIELDS` is `("kept",)`; a label with facts and `qr_payload=None` passes `_validate_data`, a label without facts reports `kept` missing; this replaces the old "needs qr_payload" assertion, a bare-code label must print without an address), `test_kept_survives_every_copy` (raw data to `LabelData` in `accept_deferred_job`, `_resolve_label_data`, `to_snapshot` and back through `snapshot_to_label`, sheet `raw_label`: each keeps an equal `kept`), `test_the_stored_label_data_round_trips_for_print_again_and_retry` (`LabelData.model_dump()` then `model_validate` equal; `cell_label` reads it), `test_snapshot_hash_ignores_the_kept_object` (two snapshots that differ only in `kept` hash alike; a snapshot hash computed before this task for an old-format snapshot equals the one computed now), `test_apply_kept_layout_wins_over_the_facts` (layout style and orientation replace the facts', no layout uses the defaults, an unknown layout kind leaves the facts), `test_every_content_type_match_has_a_kept_case` (calls `spool_kind`, `ql_layout._fields` and the engine `match` with `KEPT_LABEL`: no `MatchError`, no unhandled branch).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** The webhook and the lookup call `build_kept_facts` and attach the facts **only**; they do **not** set `content_type="kept_label"` here (no renderer until Task 5, defaults and rules until Tasks 11 to 13). The switch is Task 13 (`decision_content_type`), with a test that the lookup and the webhook give `kept_label` unless a stored line names a generic content type. A thing whose short ID is still pending has no facts (`kept` is `None`). `mypy` is part of the run: `cd backend && mypy app/schemas app/services/layout_engine.py app/services/ql_layout.py`.
- [ ] **Step 4: Run** these files plus `test_kept_label.py`, `test_kept_plugin.py` and the inbox snapshot tests. PASS. Counter-tests: drop `kept` in `snapshot_to_label`: the copy test fails naming that function; hash the whole snapshot: the hash test fails.
- [ ] **Step 5: Regenerate** (the `ContentType` enum is in the OpenAPI schema): `pnpm -C frontend gen:api` (writes `src/api/schema.gen.ts`) and `node website/scripts/export-openapi.mjs`, then `pnpm -C website check:openapi`; commit both with the task.
- [ ] **Step 6: Commit** `feat(kept): the kept_label content type carries the item's facts through every copy (1.9.0 P5b, #551)`.

---

### Task 5: The renderer foundation, the plain label and the side-by-side Kept style on QL rolls

**Files:**
- Create: `backend/app/services/kept_label/__init__.py`, `draw.py` (QR box with whole-dot modules via `ql_layout.build_box_qr` (`:291`) and `spool_label.draw.build_bare_qr` (`:95`), bold code, name wrap to N lines with `…`, front-cut path, width measuring, arrangement helpers), `ql.py`, `plain.py` (the P4 label from the facts: `LineMap`/`kept_lines` into `LabelData` and the generic `qr_*` render), `backend/tests/unit/services/kept_label/__init__.py`, `test_ql.py`, `test_plain.py`, `conftest.py` (the mockup's invented items and the worst-case names)
- Modify: `backend/app/services/layout_engine.py` (`render`: `if is_kept_label(content_type)` is dispatched **before** `self._lookup_geometry(tape_mm)` at `:98-101`, exactly as the spool labels are, so QL 29 does not raise `UnsupportedTapeError`), `backend/app/services/ql_layout.py` (the QL variants' bands)

**Interfaces:**
- Produces: `def render_kept_label(facts: KeptFacts, qr_payload: str | None, medium: Medium) -> RenderedKept` where `RenderedKept(image: Image.Image, variant: Variant)`; `def kept_variant_for(tape_mm: int, data: LabelData) -> Variant` (pure: applies the facts of `data.kept`, builds the QL or PT `Medium`; the single entry the print paths use); `def kept_label_direction(tape_mm: int, data: LabelData) -> LabelOrientation`. The image is in the form the backend expects: an `along` variant as the along band (height 696), an `across` variant as the across image (width 696). A variant that needs the address and gets `qr_payload=None` raises `ContentTypeDataMismatchError` (missing `qr_payload`), a last safety only: the print paths ask earlier (Task 11).
- Consumes: Tasks 2 and 4.

- [ ] **Step 1: Write the failing tests** (`test_ql.py`, `test_plain.py`): `test_kept_compact_is_62_wide_with_qr_at_6_dots_per_module` (image 696 px across, QR decodes to the pinned address `https://kept.example.invalid/l/K7D2QX` = version 3, 6 px modules, quiet zone 2 modules along the feed, length at most 50 mm), `test_kept_large_is_along_with_14_dots_per_module_and_its_length_follows_the_content` (a short and a long name give different lengths, up to 200 mm; 14 is the mockup's geometry, Calculated), `test_kept_ql29_fits_306_dots_at_8_dots_per_module_and_is_not_refused_by_the_geometry_lookup` (the engine renders QL 29, which `TAPE_GEOMETRY` does not list), `test_the_code_leads_bold_and_is_grouped` (a spy on `draw.text_line` receives `K7D-2QX`), `test_worst_case_names_never_shrink_the_qr_and_end_in_an_ellipsis`, `test_one_very_long_word_is_cut_inside_the_word`, `test_nothing_is_inked_outside_the_printable_width`, `test_an_address_too_long_for_the_box_is_refused_not_shrunk` (`QrPayloadTooLongError`), `test_the_plain_label_equals_the_p4_label` (QL 102 and a QL 62 `plain` request: the image equals what `qr_three_lines` rendered from the old line map; QL 38 answers `unsupported_tape` as before), `test_the_engine_dispatches_kept_label_before_the_geometry_lookup`.
- [ ] **Step 2: Run** `pytest tests/unit/services/kept_label -q`. FAIL.
- [ ] **Step 3: Implement** the foundation, the plain label and the side-by-side QL variants (geometry from the mockup page, Spec 5.2; text at least 2.7 mm em).
- [ ] **Step 4: Run.** PASS. Counter-tests: size the QR box by the content: the worst-case test fails; build the QR with `LayoutEngine._build_qr_image`: the whole-dot test fails.
- [ ] **Step 5: Docs step:** a new table "Kept labels" in `docs/learnings/print-feasibility.md` with the QL variants and their status (Compact Printed 2026-11-09, the others Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Kept style on QL rolls (1.9.0 P5b, #551)`.

---

### Task 6: The side-by-side Kept style on P-touch tape

**Files:**
- Create: `backend/app/services/kept_label/tape.py`, `backend/tests/unit/services/kept_label/test_tape.py`
- Modify: `backend/app/services/kept_label/__init__.py` (dispatch)

**Interfaces:**
- Produces: variants `kept_tape` (24 and 18 mm, 3 lines, 4 and 3 dots/module), `kept_tape_12` (two or three lines), `kept_tape_9_short`, `text_only_9`, `one_line_short_6`, `text_only_3_5`. The image is the PT band: height equals `TAPE_GEOMETRY[w].printable_px`, width is the length.
- Consumes: Tasks 2, 4, 5; the narrow-tape helpers `spool_label.narrow` (text from the front on 3.5 mm).

- [ ] **Step 1: Write the failing tests:** per width the image height equals `TAPE_GEOMETRY[w].printable_px`; `test_9_mm_qr_decodes_to_the_bare_code_at_2_dots_per_module` (version 1, payload `K7D2QX`); `test_6_mm_qr_is_version_1_at_1_dot_per_module_and_decodes`; `test_3_5_mm_has_no_qr_and_the_text_starts_at_the_front`; `test_12_mm_with_and_without_a_path_has_three_or_two_lines`; `test_18_and_24_mm_use_the_modules_of_spec_5_2` (the pinned 37-character address, version 3, 4 and 3 dots/module); `test_text_is_at_least_2_5_mm_em_on_every_tape`; `test_a_long_name_never_overflows_the_strip_height`; `test_the_code_in_every_tape_variant_uses_the_ascii_hyphen`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: draw the full address on 9 mm: the decode test fails with a different payload.
- [ ] **Step 5: Docs step:** tape rows in the print-feasibility table (9 mm and 6 mm short code **Decided**, 24 and 18 **Calculated**) and "Open checks": the 6 mm one-dot QR and the 9 mm bare code read by Kept's scanner.
- [ ] **Step 6: Commit** `feat(kept): the Kept style on P-touch tape (1.9.0 P5b, #551)`.

---

### Task 7: Name first and Headline, side by side and stacked

**Files:**
- Create: `backend/app/services/kept_label/name_first.py`, `backend/tests/unit/services/kept_label/test_name_first.py`
- Modify: `backend/app/services/kept_label/__init__.py`

**Interfaces:**
- Produces: side by side `headline` (QL 62 across), `name_first_ql29` (90 x 29), `name_first_tape` (24, 18, 12 mm); stacked `headline_stacked` (QL 62 across: name on top, QR below, code and path last), `name_first_stacked_tape` (24 and 18 mm, as the PT band, Task 8 owns the band turn).
- The stacked addendum (Task 1) is approved.

- [ ] **Step 1: Write the failing tests:** `test_headline_length_follows_the_content`, `test_headline_name_is_the_tallest_text`, `test_name_first_ql29_is_306_dots_across_and_decodes`, `test_name_first_on_tape_fits_each_width`, `test_path_is_dropped_where_there_is_no_third_line`, `test_the_stacked_forms_put_the_name_on_top_and_the_qr_below` (position of the QR box below the name block, on the upright drawing), `test_worst_case_names`, `test_name_first_and_headline_are_the_same_drawing_on_pt_24_and_18` (known and accepted, Spec 16).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: let the name grow the QR row: the worst-case test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (all Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Name first and Headline styles (1.9.0 P5b, #551)`.

---

### Task 8: Kind bar, Tower, the stacked Kept style and the P-touch band

**Files:**
- Create: `backend/app/services/kept_label/kind_bar.py`, `tower.py`, `stacked.py`, `symbols.py` (hexagon, pin, box drawn by `ImageDraw`), `band.py`, tests `test_kind_bar.py`, `test_tower.py`, `test_stacked.py`, `test_band.py`
- Modify: `backend/app/services/kept_label/__init__.py`, `backend/app/services/ql_layout.py` (the stacked QL variants are `across` images; `KEPT_ACROSS_MAX_LENGTH_PX = ALONG_MAX_LENGTH_PX` (200 mm), applied **by the Kept renderer itself**, not by `render_across`, which keeps `ACROSS_MAX_LENGTH_PX` (50 mm, `ql_layout.py:92`) for the generic types)

**Interfaces:**
- Produces: `kind_bar` (QL 62 across, solid bar with the symbol and the white code, 6 dots/module), `kind_bar_stacked`, `kept_stacked` (QL 62 across, QR on top, 12 dots/module), `tower` (62 x 64), `tower_ql29` (29 x 44 across on a 29 mm roll, last two path steps on one line), `kept_stacked_tape`, `kind_bar_stacked_tape`, `tower_tape` (24 and 18 mm); `symbol_for(kind) -> Callable[[ImageDraw.ImageDraw, tuple[int, int, int, int]], None]`; `def to_pt_band(upright: Image.Image, printable_px: int) -> Image.Image` and `PT_ACROSS_TURN = Image.Transpose.ROTATE_90` (**the PT backend takes only a band whose height equals the head's pins: `PTouchBackend`, `ptouch_raw._ptouch_print`, `printer_models/pt.py:369-390` have no orientation argument**, so a stacked tape label is drawn upright, width = printable dots, then turned into the band here; the turn's direction is an open check for the hardware print, Task 19).

- [ ] **Step 1: Write the failing tests:** `test_the_three_kinds_have_three_different_symbols`, `test_the_kind_bar_is_a_solid_band_of_the_declared_height_and_the_code_is_white`, `test_tower_qr_is_centred_on_top_and_decodes`, `test_tower_on_ql29_keeps_the_last_two_steps_of_the_path_and_is_across_on_a_roll_without_an_across_layout`, `test_a_stacked_tape_image_is_the_band` (the image **height** equals `TAPE_GEOMETRY[w].printable_px`; turning it back by the inverse of `PT_ACROSS_TURN` gives an upright image whose **width** is the printable dots, the QR across that width at 4 and 3 dots/module, decoding to the address), `test_across_on_12_mm_tape_is_replaced_by_along_and_says_so`, `test_every_style_has_a_stacked_form_on_ql62_and_tape_24_and_18` (Spec 5.2 table), `test_the_direction_is_part_of_the_answer`, `test_a_stacked_ql62_label_is_not_cut_at_50_mm_and_keeps_its_qr_size` (long name and path: longer than 50 mm and at most 200 mm, the QR still 12 dots/module and decoding; beyond 200 mm the last line ends in an ellipsis), `test_other_content_types_keep_the_50_mm_across_cap` (`qr_three_lines` on QL 62 across is still cut at 50 mm).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: ignore the direction: the stacked tests fail; keep the 50 mm cap for `kept_label`: the not-cut test fails; skip the band turn: the band-height test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (solid bar: print test; stacked, tower and the band turn: Calculated, and the open check "which way does the stacked tape label read").
- [ ] **Step 6: Commit** `feat(kept): the Kind bar, Tower, stacked forms and the P-touch band (1.9.0 P5b, #551)`.

---

### Task 8b: The Classic style (the rc.2 label as a sixth style)

**Added 2026-12-17 (maintainer decision, Spec M11):** labels already printed with 1.9.0-rc.2 are stuck on containers; reprints must look the same. Classic is the P4/rc.2 label (QR, name, line 2 = place path or brand and model, `Kept <code>`), offered for **every kind**, only **where rc.2 printed it**: QL 62, QL 102 and sheet cells (the plain renderer of Task 5 and the P4 sheet mapping). On QL 29 and every PT width it has no form and falls back per Spec 5.3 with `fallback_from == CLASSIC`. Stored rc.2 Kept defaults and Kept rules migrate to Classic (Task 12), so an update changes no printed label.

**Files:**
- Modify: `backend/app/schemas/kept_style.py` (`KeptStyle.CLASSIC = "classic"`, last in the enum and every list), `backend/app/integrations/kept/styles.py` (Classic rows: `classic` on QL 62 and QL 102 in the P4 direction of that roll and on cells; QL 102 with Classic and with any other style both draw the P4 label, `has_kept_variants` unchanged; the fallback order of Spec 5.3 gains Classic only as a **requested** style, it is never a fallback target before `plain`), `backend/app/schemas/label_data.py` (`KeptFacts.classic: ClassicLayout | None` with `content_type: Literal` of the four P5a Kept content types and `layout_preset: str | None`, bounded like the other facts; `None` = the P4 default), `backend/app/services/kept_label/plain.py` (`plain_request` honours `facts.classic`: the stored content type, fitted to the item's lines by `fit_content_type`, and the stored preset; without it the P4 default as today), `backend/app/services/kept_label/__init__.py` (dispatch `classic` to the plain renderer on QL 62 as well), `backend/app/services/layout_engine.py` only if the generic layout needs the preset passed, `backend/app/sheets/cell_render.py` **left to Task 9** (Task 9 maps a Classic cell to the P4 sheet mapping), `docs/superpowers/specs/2026-12-16-p5b-kept-label-layouts-design.md` (already amended by the controller: M9, 5.2 row, 5.3, 14)
- Test: `backend/tests/unit/services/kept_label/test_classic.py`, `backend/tests/unit/integrations/test_kept_styles.py` (grid extended)

**Interfaces:**
- Produces: `KeptStyle.CLASSIC`; `ClassicLayout(content_type, layout_preset)`; variant id `classic`; `resolve_variant(CLASSIC, d, kind, QL 29 | PT *)` gives the Kept style's variant with `fallback_from == CLASSIC`.
- Consumes: Tasks 2, 4, 5.

- [ ] **Step 1: Write the failing tests:** `test_classic_on_ql_62_is_byte_identical_to_the_rc2_label` (for a container, a place and a thing, with the default and with each of the four stored content types and a stored preset: the image equals what the generic engine draws from the P4 line map and that content type and preset, i.e. the rc.2 path; decode the QR), `test_classic_on_ql_102_is_the_p4_label`, `test_classic_on_ql_29_and_on_every_tape_falls_back_and_says_so` (`fallback_from == CLASSIC`, no refusal), `test_classic_is_offered_for_every_kind`, `test_every_medium_resolves_for_every_style_direction_and_kind` (the existing grid now with six styles), `test_classic_facts_are_bounded_and_unknown_content_types_are_refused` (422 from the schema), `test_an_item_without_classic_layout_prints_the_p4_default`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus `tests/unit/services/kept_label`, `test_kept_styles.py`, mypy. PASS. Counter-tests: ignore `facts.classic` in `plain_request`: the byte-identical test fails for the non-default content types; let QL 29 draw `classic`: the fallback test fails.
- [ ] **Step 5: Regenerate** `schema.gen.ts` and `website/openapi/labelyard.json`; **docs step:** the Classic row in `print-feasibility.md` ("the rc.2 label, Printed: the maintainer's container labels of 2026-12").
- [ ] **Step 6: Commit** `feat(kept): the Classic style keeps the rc.2 label (1.9.0 P5b, #551)`.

---

### Task 9: Sheet cells, with the direction turned in the cell

**Files:**
- Modify: `backend/app/sheets/cell_render.py` (`_FRACTIONS` at `:101` has no entry for `KEPT_LABEL`, which raises `KeyError` at `:459`: the Kept cell is drawn by its own renderer and skips the fractions; `map_content_type` keeps `KEPT_LABEL`; `RasterCellRenderer.render(content_type, data, box_w_mm, box_h_mm, dpi)` at `:415` gains an optional `geometry: Geometry | None = None` and dispatches `KEPT_LABEL` to `render_kept_cell`; **the callers pass the geometry** so the renderer knows the cell, not only its content box: `sheet_page.py:453-455` (`g` is in scope), `sheets/print_service.py:852` and `:1000`), `backend/app/sheets/print_service.py` (`_drawn_content_type`, `allow_qr_for`; `raw_label` at `:540` keeps `kept`, Task 4), `backend/app/services/kept_label/cell.py`
- Test: `backend/tests/unit/sheets/test_kept_cell.py`, `backend/tests/unit/services/kept_label/test_cell.py`

**Interfaces:**
- Produces: `def render_kept_cell(facts: KeptFacts, qr_payload: str | None, box_w_mm: float, box_h_mm: float, dpi: int, direction: LabelOrientation | None, *, allow_qr: bool, geometry: Geometry | None) -> Image.Image` (the content box is what it draws into; **the variant is chosen from the cell** `geometry.label_w` x `geometry.label_h`, in hundredths of a millimetre, not from the box: the inset depends on the corner radius, `_BASE_INSET_HMM = 100` plus the radius part, `cell_render.py:79,141-150`; without a geometry (a bare box) the thresholds are applied to the box plus `2 * _BASE_INSET_HMM`); variants `kept_cell_3`, `kept_cell_2`, `qr_and_code`, `headline_cell`, `kind_bar_cell`, `tower_cell`; `across` renders for the swapped canvas and rotates by 90 degrees.

- [ ] **Step 1: Write the failing tests:** the cells of the mockup (A4 24-up 70 x 36 in the Kept style, Headline and Kind bar; Letter 30-up 66.7 x 25.4; A4 40-up 45.7 x 25.4; A4 65-up 38.1 x 21.2 two lines; 189-up 25.4 x 10 QR and code; portrait 63.5 x 88.9 tower; **Classic (Task 8b, M11) in the 70 x 36 cell draws byte-identical to the P4 sheet mapping of rc.2**, test `test_a_classic_cell_is_the_rc2_cell`), one decode assertion each, **with the cell passed through `content_box` as the pipeline does**; `test_a_cell_without_qr_draws_text_only_and_needs_no_web_address`; `test_a_cell_below_10_mm_is_refused_by_check_item_fits`; `test_the_variant_follows_the_cell_not_a_name` (a custom 50 x 30 cell gets `kept_cell_3`); `test_across_in_a_portrait_cell_draws_a_side_by_side_label_turned`; `test_automatic_tower_in_a_portrait_cell_draws_the_tower_unturned_and_explicit_across_turns_it` (the portrait Tower test above runs through `render_kept_cell` with `direction=None`, then with `across`, in the same 63.5 x 88.9 cell); `test_across_in_a_70x36_cell_draws_qr_and_code_turned_and_the_tower_falls_back`; `test_the_kept_label_does_not_hit_the_fractions_table` (no `KeyError`); `test_a_rounded_cell_picks_the_variant_of_the_cell_not_of_its_smaller_box` (a 38.1 x 21.2 cell with a large corner radius still gets the two-line variant, a cell just below 25 mm height gets two lines whatever the radius, and the callers at `sheet_page.py:453` and `sheets/print_service.py:852,1000` pass the geometry); `test_a_sheet_item_with_kept_facts_prints_through_resolve_items_and_print_again` (the facts reach the renderer from the sheet `raw_label`, the stored job label and `reservation`).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the existing sheet tests (unchanged). PASS. Counter-test: compare thresholds with the content box instead of the cell: the rounded-cell test fails.
- [ ] **Step 5: Docs step:** sheet rows in the print-feasibility table.
- [ ] **Step 6: Commit** `feat(kept): Kept labels on sheet cells (1.9.0 P5b, #551)`.

---

### Task 10: Every print path resolves the Kept variant and its direction

**Files:**
- Modify: `backend/app/services/print_service.py`: `_resolve_layout_for` (`:213`) takes the label data as an optional argument and, for `kept_label`, returns `(kept_label_direction(tape_mm, label), None)` instead of `resolve_layout` (which refuses `across` on PT and QL 29); `_submit_label` (`:424`) resolves the layout **before** the label data exists, so a Kept label gets a provisional direction first and the layout is resolved **again after `resolve(tape_mm)`** with the label, as the existing `fallback` branch does for spool labels (`:445-452`), and the stored `options` carry the final direction; `_complete_deferred` (`:626-660`, webhook) resolves a Kept label the same way instead of `_resolve_layout(tape_mm, options)`; `submit_batch_job` (`:831-910`): the `others` list (`:833`) and `SpoolLabelOnlyTapeError` (`:835`) exclude `kept_label` where `has_kept_variants` is true, a Kept label takes **no part in choosing the batch flag** (as a spool label, `deciding` at `:845`), an all-Kept batch takes its first item's variant direction, and every Kept image is turned by a new `kept_label_for_batch(image, variant_direction, batch_orientation)` in `backend/app/services/kept_label/batch.py` (same direction: unchanged; an `along` image in an `across` batch: `ROTATE_270`; an `across` image in an `along` batch: `ROTATE_90`, the inverse of the backend's `ROTATE_270` at `brother_ql_backend.py:119`; P-touch batches need none, their images are bands); `backend/app/services/layout_engine.py` (the `kept_label` dispatch of Task 5 stays before `_lookup_geometry`); `backend/app/services/render_check.py`: `validate_layout` (`:77`) returns early for a cart whose Kept labels have variants on the tape as it does for spool labels, and the verdict branch at `:169` does not call a Kept label "only the spool label prints here" on QL 29; `backend/app/printer_backends/exceptions.py` unchanged
- Test: `backend/tests/unit/services/test_print_service_kept.py`, `backend/tests/unit/services/test_kept_batch.py`, `backend/tests/unit/services/test_render_check_kept.py`

**Interfaces:**
- Consumes: `kept_variant_for`, `kept_label_direction` (Task 5), `to_pt_band` (Task 8).
- Produces: `kept_label_for_batch(image: Image.Image, variant_direction: LabelOrientation, batch_orientation: LabelOrientation | None) -> Image.Image`.

- [ ] **Step 1: Write the failing tests:** `test_submit_label_resolves_the_direction_after_the_label_data` (a stacked Kept label on QL 62 stores `orientation=across`; Tower on QL 29 stores across without `UnsupportedTapeError`; the job payload is re-rendered identically after a restart), `test_a_kept_label_prints_on_ql_29_and_is_not_refused_as_spool_only` (single print, batch, `render_check`), `test_a_batch_of_a_side_by_side_and_a_stacked_label_prints_each_in_its_own_direction` (simulate the backend's rotation: each image equals its single-print result), `test_a_kept_label_does_not_decide_the_batch_flag`, `test_an_all_kept_batch_takes_the_first_items_direction`, `test_complete_deferred_resolves_a_kept_label_on_ql_29_pt_and_ql_62`, `test_a_stored_direction_the_medium_cannot_print_prints_the_other_and_never_fails`, `test_pt_across_is_resolved_without_resolve_layout_refusing_it`, `test_render_check_gives_a_kept_label_a_verdict_on_ql_29`, `test_retry_and_print_again_rerender_a_kept_job_from_the_stored_payload` (the facts and the final direction are in the payload).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the spool-label print tests unchanged. PASS. Counter-tests: resolve the layout before the label data: the first test fails; let a Kept label decide the batch flag: the flag test fails.
- [ ] **Step 5: Commit** `feat(kept): every print path resolves the Kept variant and its direction (1.9.0 P5b, #551)`.

---

### Task 11: The QR content and the web address per medium, and ADR 0090

**Files:**
- Modify: `backend/app/integrations/kept/label.py` (`qr_payload_for(variant, code, settings) -> str | None`, `needs_web_address(content_type, kept, tape_mm) -> bool`), **the checks that today ask `has_qr(content_type)`**: `backend/app/integrations/links.py:222-240` (`printable_label(needs_qr=...)`: the caller passes `needs_web_address(...)`), `backend/app/inbox/resolve.py:158-169` (a line with a `kept_style` layout: the variant on the printer's tape decides; without a tape, an address is required only if a variant of that style on any tape needs it), `backend/app/api/routes/print.py:301` (inside `_submit_label`'s `resolve(tape_mm)` the tape is known: `printable_label(..., needs_qr=needs_web_address(content_type, label.kept, tape_mm))`), `backend/app/api/routes/lookup.py:239` (`label_blocked` stays an advice: the answer adds `label_blocked_for: "address"`, and the dialog blocks only where the chosen printer's variant needs the address), `backend/app/inbox/sources.py:213` (`_kept_preview`: `blocked` by `needs_web_address` for the printer the tester is given), `backend/app/inbox/kept_execute.py:312-326` (`check_web_address`: **reads the loaded tape while it prepares**, through a new public `PrintService.loaded_tape_mm() -> int | None` that wraps `_read_roll` (`print_service.py:314`) and returns `None` when the status cannot be read; with a tape the refusal is answered **before the delivery is reserved**; without a tape the check is skipped and the deferred path decides), **`backend/app/sheets/print_service.py:561-566`** (the sheet's web-address refusal asks `has_qr(_drawn_content_type(...))`: for a Kept label it asks `needs_web_address` of the **cell's variant** with `allow_qr` of the sheet it lands on, so a sheet without QR and no address prints text, and a cell variant with the address and no address refuses with `web_address_required`), `backend/app/services/print_service.py` (new public `loaded_tape_mm() -> int | None` that **catches the preflight's errors** (`PrinterOfflineError`, a disabled printer, an unreadable status, a die-cut roll) and returns `None` so the deferred path decides; `_complete_deferred` raises `WebAddressRequiredError` when the variant at the tape read then needs the address and `qr_payload` is `None`; `_DEFERRED_FAILURE_MESSAGES` at `:98` gets `"web_address_required": "A web address is required for this label."`; `print_error_codes.py:48` already maps the exception), `docs/decisions/0088-*.md` (header only), `docs/decisions/0090-the-qr-of-a-kept-label-follows-the-medium.md`, README and register
- Test: `backend/tests/unit/integrations/test_kept_qr_content.py`, `backend/tests/integration/test_kept_print_without_web_address.py`

**Interfaces:**
- Produces: `qr_payload_for`: `"address"` gives `stored_code_link("kept", code, store)`, `"short_code"` gives the folded 6-character code, `"none"` gives `None`; `needs_web_address(content_type, kept, tape_mm)` is true only for a Kept label whose variant on that tape has `qr == "address"` (the other `has_qr` users keep `has_qr`; `has_qr(KEPT_LABEL)` stays true as "may draw a QR code").
- Consumes: Tasks 2, 4 to 10.

- [ ] **Step 1: Write the failing tests** (they run here because the renderers exist now): `test_the_bare_code_is_the_six_character_code_and_encodes_as_version_1` (decoded from the rendered 9 mm bitmap), `test_9_mm_tape_prints_without_a_web_address` (single print, webhook, sheet-free), `test_12_mm_tape_without_a_web_address_answers_422_web_address_required` (the error code of ADR 0088, unchanged), `test_the_webhook_answers_422_before_it_reserves_when_the_loaded_tape_needs_the_address` (no reservation row, no job), `test_the_webhook_accepts_on_9_mm_without_an_address`, `test_a_sheet_item_with_allow_qr_false_and_no_address_prints_text` and `test_a_sheet_cell_that_draws_the_address_without_one_refuses_with_web_address_required` (`sheets/print_service.py:561`), `test_loaded_tape_mm_returns_none_when_the_printer_is_offline` (and when disabled, status unreadable or die-cut) and `test_the_webhook_then_accepts_and_the_deferred_job_decides`, `test_a_tape_change_after_accepting_fails_the_deferred_job_with_web_address_required` (the failure message from `_DEFERRED_FAILURE_MESSAGES`),  `test_the_payload_label_url_is_never_used`, `test_a_bare_code_is_never_caller_text`, `test_the_preview_and_the_tester_block_by_the_printers_tape` (`sources.py:213`), `test_the_lookup_answer_names_which_variants_need_the_address`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: make `needs_web_address` always true: the 9 mm tests fail with `web_address_required`; skip the prepare check: the before-reserve test fails (a reservation exists).
- [ ] **Step 5: ADR 0090 / D81** (owner side): **Supersedes 0088**, restated completely (rules 1 to 4 of 0088 adapted: the address for the variants that carry it, the bare code on 9 and 6 mm, the webhook reads the loaded tape and refuses before reserving, the deferred failure code as the fallback); only the header of 0088 changes (`Status: Superseded by 0090`, `Superseded by`); index and register rows of both; Related 0033, 0071, 0081.
- [ ] **Step 6: Commit** `feat(kept): the QR holds the bare short code on 9 and 6 mm tape, the address is checked per tape (1.9.0 P5b, #551)`.

---

### Task 12: Settings keys, the migration, their consumers and ADR 0089

**Files:**
- Modify: `backend/app/settings_store/registry.py` (new `style` per kind; `orientation` gets `auto` as a choice and default; `content_type` and `layout_preset` renamed to `classic_content_type` and `classic_layout_preset`, which keep `KEPT_LABEL_CONTENT_TYPES` and `KEPT_LABEL_PRESETS` as their choices, M11), `backend/app/schemas/label_data.py` (`LabelDefaults`: `style` added, `content_type` and `layout_preset` removed, `orientation` stays), `backend/app/integrations/kept/label.py` (`label_defaults_for` reads style and direction), **the consumers of the removed fields, in the same commit so the tree stays green, with a bridge until Task 13:** `backend/app/integrations/kept/label.py:118-122` (`decision_content_type` reads `defaults.content_type`: it falls back to `fit_content_type("qr_three_lines", lines)`, the P5a default, and a stored `content_type` layout still wins as in P5a), `backend/app/inbox/sources.py:28,250` (imports `KEPT_LABEL_CONTENT_TYPES`: the Kept rule source gets the same four types as a literal constant `KEPT_RULE_CONTENT_TYPES`, which Task 13 removes), `backend/app/inbox/rules.py:246-250` (`preset_default` takes `source.content_types[0]`: unchanged through the literal, same value), `backend/app/inbox/kept_execute.py:250` (`_content_type_of`), `:367` (`_park_unit` keeps writing the `content_type` layout until Task 13) and `:417` (`defaults.layout_preset`: the P5a option is built from the new `orientation` and no preset), `backend/app/api/routes/inbox.py:444` (`defaults.content_type`: removed from the answer), `backend/app/integrations/kept/plugin.py`; `docs/decisions/0089-a-kept-labels-style-and-direction-are-set-per-kind-and-the-variant-follows-the-medium.md`, README and register
- Create: `backend/alembic/versions/2026_12_16_0001-<rev>_kept_label_style.py` (`down_revision = "20261213i4"` or the head at implementation time), `backend/tests/integration/test_migration_<rev>.py` (uses `tests/helpers/db_1_7_1`: `migrate`, `build_db_1_7_1`), `backend/tests/unit/integrations/test_kept_label_defaults.py`

**Interfaces:**
- Produces: setting keys `integrations.kept.label.<kind>.style` (default `kept` on a fresh install, `classic` after the migration of stored rc.2 values) and `.orientation` (`auto|across|along`, default `auto`), plus `.classic_content_type` and `.classic_layout_preset` (read only by Classic; defaults = the P4 defaults; Spec 9.2); `def kept_style_of(store, kind) -> tuple[KeptStyle, LabelOrientation | None]`; `LabelDefaults.style: str`.

- [ ] **Step 1: Write the failing tests.** Migration (frozen copy, imports nothing from `app`): `test_a_stored_content_type_becomes_style_classic_and_keeps_the_content_type` (M11), `test_a_stored_layout_preset_becomes_classic_layout_preset`, `test_a_migrated_default_renders_byte_identical_to_rc2` (QL 62, a container with brand and model), `test_a_stored_orientation_is_kept`, `test_a_kind_without_stored_rows_gets_no_row`, `test_kept_rules_and_the_kept_default_with_a_content_type_layout_become_classic_with_that_content_type` (`print_rules` and `integration_print_defaults`), `test_rules_of_other_sources_are_untouched`, `test_parked_lines_keep_their_layout_and_fields`, `test_downgrade_restores_content_type_and_preset_from_the_defaults`, `test_the_migration_equals_the_table_in_the_spec`; settings: `test_fresh_defaults_are_kept_and_auto_with_p4_classic_keys`, `test_an_unknown_style_is_refused_422`, `test_the_old_keys_are_renamed_to_the_classic_keys`, `test_label_defaults_carry_the_style_and_no_content_type`, `test_the_p5a_executor_reads_the_new_defaults` (the former `layout_preset` read at `kept_execute.py:417`), and **the P5a tests that prove the tree green at this commit**, run unchanged: `tests/unit/inbox/test_kept_rule_source.py`, `tests/unit/inbox/test_rule_tester_kept.py`, `tests/unit/inbox/test_rules_engine.py`, `tests/integration/api/test_kept_label_webhook_routing.py`, `test_kept_label_webhook_gates.py`, `test_kept_label_webhook_burst.py`, `test_kept_label_webhook_leaks.py`, `test_kept_label_routes.py`, `test_kept_inbox_sheet.py`, `test_kept_sheet_routes.py`, `test_kept_lookup_routes.py`, `test_print_rules_test_kept.py`, `tests/integration/test_kept_once_database.py`, plus `mypy app`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** the changed files plus the settings registry tests, the P5a Kept tests and `mypy app`. PASS. Counter-test: skip the rule rewrite: the rules test fails.
- [ ] **Step 5: ADR 0089 / D80** (owner side): style and direction per kind, variant per medium by a pure function with a fixed fallback; the per-kind content type and preset replaced; the rule layouts and defaults of source `kept` migrated; Related 0071, 0081, 0087. Index and register.
- [ ] **Step 6: Docs step:** the Kept settings text in `website/src/content/docs/integrations/kept.md` (en and de) and any `docs/site` page naming the old fields.
- [ ] **Step 7: Commit** `feat(kept): the label format per kind is a style and a direction (1.9.0 P5b, #551)`.

---

### Task 13: The `kept_style` layout kind, the inbox, rules and API (complete)

**Files:**
- Modify: `backend/app/inbox/layouts.py` (`LayoutKind` at `:53` holds one `content_type` enum and `validate_layout` (`:67-76`) reads `layout["content_type"]`: `LayoutKind` gains a validator callable; `kept_style` validates `{style, orientation?, classic?: {content_type, layout_preset?}}` (`classic` only with style `classic`, M11), unknown values `422 invalid_request`), **every reader of `layout["content_type"]`**: `backend/app/inbox/rule_tester.py:64,104`, `backend/app/inbox/sheet_plan.py:83` (`ContentType(line.layout["content_type"])` breaks for a `kept_style` line: use the Kept path), `backend/app/inbox/resolve.py:167`, `backend/app/integrations/kept/label.py:118` (`decision_content_type`: a `kept_style` layout or none gives `kept_label` and `apply_kept_layout`; a stored `content_type` layout still prints as stored), `backend/app/inbox/rule_admin.py:166` (`source.content_types` check: `RuleSource` gains `layout_kind`, default `content_type`; `kept` is `kept_style`), `backend/app/api/routes/inbox_sheet.py:156`, `backend/app/inbox/grocy_execute.py:95` (Grocy only, unchanged, tested), `backend/app/inbox/sources.py` (`_kept_preview`; `RULE_SOURCES["kept"]` offers the six styles), `backend/app/inbox/kept_execute.py` (`_park_unit` at `:334` writes `layout={"kind": "kept_style", ...}` and a snapshot carrying `kept`; `_print_accept` at `:391` applies `apply_kept_layout`; `_content_type_of` at `:250`), `backend/app/api/routes/print_rules.py:121` (`IntegrationRulesRead.layouts: list[str]` cannot carry styles and a direction: it gains `layout_kind: str`, `styles: list[str]` (empty for other sources) and `directions: list[str]`; `layout_kinds` at `:150`), `backend/app/api/routes/inbox_print.py:193` (`ContentType(line.layout["content_type"])` for the line's print), `backend/app/api/routes/inbox_refresh.py:375` (`validate_layout(line.layout)["content_type"]` when a refresh draws the label), `backend/app/api/routes/inbox_preview.py:143` (`_content_type(row, layout)`) and `:348,408,477` (`layout_preset` is a QL option, the Kept preview takes the layout), and the render preview and check routes (`layout_preset` is a QL option, the Kept preview takes the layout), `backend/app/api/routes/inbox_*.py` (the layouts offered per source; the resolved variant and the available directions in the check and preview answers), `backend/app/api/routes/lookup*.py`
- Test: `backend/tests/unit/inbox/test_kept_style_layout.py`, `backend/tests/integration/test_kept_style_end_to_end.py`

**Interfaces:**
- Produces: layout `{"kind": "kept_style", "style": <KeptStyle>, "orientation": "across"|"along"}`; the answers carry `variant: {id, style, direction, arrangement, fallback_from, direction_note, short_code_qr: bool}` and `directions: {across: {available, reason}, along: {available, reason}, hidden: bool}` (`hidden` true for die-cut media, which the QL models refuse today as `media_type_mismatch`); `IntegrationRulesRead.layout_kind`, `.styles`, `.directions`.
- Consumes: Tasks 2, 4, 10 to 12.
- **A Kept item without facts** (a thing whose short ID is still pending; a stored legacy line) prints the **generic label from its lines** (`qr_two_lines` or `qr_three_lines` as the item's lines allow), never a 422: `decision_content_type` falls back when `label.kept is None`. Test: `test_an_item_without_facts_prints_its_generic_label`.

- [ ] **Step 1: Write the failing tests:** `test_an_item_without_facts_prints_its_generic_label`, `test_the_select_of_a_kept_line_offers_the_five_styles_and_no_generic_layout`, `test_the_rule_source_kept_offers_only_styles_and_the_rules_read_says_so`, `test_another_source_still_offers_its_generic_layouts`, `test_a_line_with_a_stored_generic_layout_still_prints_as_stored`, `test_a_kept_style_line_plans_a_sheet` (`sheet_plan.py:83` does not raise), `test_a_kept_style_line_prints_refreshes_and_previews` (one parked Kept line with a `kept_style` layout: print (`inbox_print.py:193`), refresh with a changed candidate (`inbox_refresh.py:375`), single-line preview (`inbox_preview.py:143`): each answers 200 with the Kept variant, none a `KeyError` or `InboxLineError`), `test_kept_style_unknown_value_is_422`, `test_lookup_webhook_tester_and_cart_print_the_same_label_for_the_same_item` (one fixture, four entry points, equal rendered bytes), `test_a_decision_without_a_layout_uses_the_kinds_style_and_direction`, `test_a_parked_line_stores_the_kept_style_layout_and_the_facts`, `test_a_stored_direction_the_medium_cannot_print_prints_the_other_and_says_so`, `test_the_preview_names_the_variant_the_available_directions_and_the_hidden_flag`, `test_a_rule_that_names_a_generic_content_type_for_a_non_kept_source_is_unchanged`, `test_the_p5a_webhook_tests_still_pass_with_the_style_expectations`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the P5a Kept tests and `mypy app`. PASS. Counter-test: build the label per entry point separately: the equal-bytes test fails.
- [ ] **Step 5: Regenerate** `frontend/src/api/schema.gen.ts` and `website/openapi/labelyard.json`; commit with the task.
- [ ] **Step 6: Commit** `feat(kept): the inbox and the rules offer Kept styles and a direction, one builder everywhere (1.9.0 P5b, #551)`.

---

### Task 14: Mockups P5b-2 to P5b-5 for approval (no product code)

**Files:**
- Create: `docs/designs/1.9.0/p5b-02-kept-settings-style.html`, `p5b-03-kept-print-dialog.html`, `p5b-04-kept-inbox-select.html`, `p5b-05-kept-rule-editor.html`, PNGs under `docs/designs/1.9.0/png/`
- Modify: `docs/designs/1.9.0/src/pages/` (one module per page), `docs/designs/1.9.0/README.md`

- [ ] **Step 1:** Load the design skills. Build the four pages in the style of the P5a mockups, 1280 and 390 px, 390 x 500 with the keyboard, light and dark: P5b-2 settings (six style cards per kind; choosing Classic shows its two selects, content type and preset, with the rc.2 choices, M11; the preview for the active printer's medium, the direction Automatic, Across, Along, copies); P5b-3 print dialog (style, resolved variant, direction note, the `short_code_qr` note on 9 and 6 mm); P5b-4 inbox select (six styles, the direction control in every state of Spec 5.5: Tower fixed, tape 12 mm and below Across disabled with its reason, QL 29, a cell turned, hidden for die-cut, the "Previous layout" entry); P5b-5 rule editor (the six styles and the direction, no generic layouts).
- [ ] **Step 2:** Rebuild and shoot, `sh docs/designs/1.9.0/src/leakcheck.sh`.
- [ ] **Step 3:** Commit `docs(design): Kept style settings, dialog, inbox select, rule editor mockups (1.9.0 P5b, #551)`; ask the maintainer for approval; Tasks 15 to 17 wait for it.

---

### Task 15: Settings UI (style and direction per kind)

**Files:**
- Modify/Create under `frontend/src/features/settings/integrations/`: the Kept tab renders registry settings generically (`grep integrations.kept.label` finds only `keptWebhook.ts`), so this task adds a dedicated block `KeptLabelFormat.tsx` rendered from `IntegrationSettingsPage.tsx` for Kept (locate the Kept tab's label section there first); `frontend/src/features/lookup/api.ts:70-77` (`labelDefaultsOf` returns `null` unless `content_type` and `layout_preset` are present: it reads `style` and `orientation` now); Lingui catalogs
- Test: `frontend/src/features/settings/integrations/KeptLabelFormat.test.tsx`, `frontend/src/features/lookup/api.test.tsx` (`labelDefaultsOf`), `frontend/e2e/kept-label-style.spec.ts`

**Interfaces:** Consumes the settings keys and `label_defaults` of Tasks 12 and 13 from `schema.gen.ts`; no rule in the client (the variant and the available directions come from the server).

- [ ] **Step 1: Write the failing tests:** the six cards per kind render in the fixed order; choosing one saves `style`; choosing Classic shows and saves `classic_content_type` and `classic_layout_preset`, the other styles hide them; the direction select saves `orientation` with the options Automatic, Across, Along; the preview comes from the preview route; a failed save shows an error and no stale selection; `labelDefaultsOf` accepts the new answer and rejects an unknown style; with the keyboard open on 390 x 500 the field and the primary button stay in view.
- [ ] **Step 2: Run** `pnpm -C frontend test KeptLabelFormat`. FAIL. **Step 3: Implement** to the approved P5b-2. **Step 4: Run** plus `pnpm -C frontend lint typecheck`. PASS. Counter-test: render the old fields: the absence test fails.
- [ ] **Step 5: Commit** `feat(ui): the Kept label format per kind is a style and a direction (1.9.0 P5b, #551)`.

---

### Task 16: Inbox select and print dialog (styles and direction)

**Files:**
- Modify: `frontend/src/features/inbox/api.ts` (`layoutOf` at `:31` and `setLayout` at `:85` are content-type-centric: they take a layout value, `kept_style` included), `frontend/src/features/inbox/InboxPage.tsx:50,496`, `frontend/src/features/inbox/InboxLine.tsx:120` (the select of a Kept line: five styles, the direction control, the read-only "Previous layout" entry), `frontend/src/features/lookup/cart.ts`, `frontend/src/features/lookup/apps.ts`, `ItemView.tsx`, `LabelSources.tsx` (sources without `in_place`), `ItemPreview.tsx`, `PrinterPicker.tsx` (the printer's tape feeds the preview request)
- Test: `frontend/src/features/inbox/KeptLayoutSelect.test.tsx`, `CartLayout.test.tsx` (extended), `frontend/src/features/lookup/keptDefaults.test.tsx` (moved to the new answer), `frontend/e2e/kept-inbox-select.spec.ts`

- [ ] **Step 1: Write the failing tests:** a Kept line lists the six styles and none of the six generic layouts; another source's line lists its own; choosing Tower fixes Across and disables Along with the reason; across on 12 mm tape is disabled with the server's reason; on QL 29 Across is enabled for the Tower only; a turned cell with no variant falls back and says so; the control is hidden when the answer says `hidden`; an old line shows "Previous layout" and keeps it until a style is chosen; the saved layout is `{"kind": "kept_style", ...}`; the preview shows the variant, its arrangement and the direction note from the server; the `short_code_qr` note shows on 9 and 6 mm.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-3 and P5b-4. **Step 4: Run** the changed tests plus the new Playwright spec. PASS. Counter-test: enable Along for Tower: the control test fails.
- [ ] **Step 5: Commit** `feat(ui): a Kept line chooses a style and a direction (1.9.0 P5b, #551)`.

---

### Task 17: Rule editor and tester

**Files:**
- Modify: `frontend/src/features/settings/rules/` (the Kept decision's layout field offers only the six styles and the direction; it reads `layout_kind`, `styles` and `directions` of `IntegrationRulesRead`, Task 13), tests `RuleTester.kept.test.tsx`, `RuleEditor.kept.test.tsx`

- [ ] **Step 1: Write the failing tests:** a Kept decision offers the six styles and the direction and no generic content type; a migrated rule shows the Kept style; the tester shows the winning decision's variant, direction and note; other sources are unchanged.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-5. **Step 4: Run.** PASS. Counter-test: drop the variant line: the tester test fails.
- [ ] **Step 5: Commit** `feat(ui): Kept rule decisions name a style and a direction (1.9.0 P5b, #551)`.

---

### Task 18: Docs and the hardware check

**Files:**
- Modify: `website/src/content/docs/integrations/kept.md` and `de/integrations/kept.md` (styles, side by side and stacked, the direction per medium and what the UI shows where one is not possible, the bare code on narrow tape and what it means for a phone camera, the full place path), `backend/app/integrations/kept/README.md`, `README.md` (one line), `docs/learnings/print-feasibility.md` (after the maintainer's report), `docs/site` pages naming the old settings
- Test: `pnpm -C website build`, `pnpm -C website check:openapi`, `sh docs/designs/1.9.0/src/leakcheck.sh`

- [ ] **Step 1: Docs (en, de)** from Spec 5 to 9; the two tables of Spec 5.2; what an update changes (the label looks different, stored values and rules migrated, old lines keep their layout).
- [ ] **Step 2: Hardware.** Ask the maintainer to print on one QL 62 (Kept compact, Kept large, one stacked, Kind bar, Tower), one QL 29 (Kept, Name first, Tower), one P-touch (24 or 18 mm side by side and stacked, **which way the stacked label reads**, 9 and 6 mm with the bare code: does Kept's scanner read it), one label sheet (24-up, 65-up, 189-up, one turned). Record each result (invented names, size, result) in `docs/learnings/print-feasibility.md`, move "Calculated" rows to "Printed" or mark them not recommended, set `PT_ACROSS_TURN` to the turn that reads right; fix the spec table in the same commit if a print refutes it. The builder never fakes a print.
- [ ] **Step 3:** `pnpm -C website build`, the leak check; commit `docs(kept): label styles per medium (1.9.0 P5b, #551)`.

---

### Task 19: ADR reconciliation and ship gate

**Files:**
- Modify: whatever the reviews find; this plan's checkboxes; `docs/decisions/` rows if an ADR is missing

- [ ] **Step 1: ADR reconciliation** (milestone rule): table Decision, Source, Record, Status for M1 to M10 and B1 to B10 of the spec; 0089, 0090 and 0091 `Accepted`; 0088 shows `Superseded by 0090`; no merged ADR edited in its text; the table goes into the PR description.
- [ ] **Step 2: Whole-branch review** on the most capable model with the repository and the four lenses (`code-review-lenses.md`): Taint (Kept text and the code reaching a QR or a log), Outcome (render each variant of both tables on every print path, decode, compare with the spec), unchanged dependencies (`LayoutEngine` dispatch, `resolve_layout`, the spool-label paths, the sheet pipeline, `accept_deferred_job`, the P5a webhook), Runtime/temporal (the migration order with P5a data, a QR built before the web address is set, a direction chosen before the medium changes, a tape changed between accept and print). Run the self-sweep of "later" promises (`grep` the repo for `noch nicht`, `not yet`, `P5b`, `In <`) and fix every stale statement.
- [ ] **Step 3:** open the PR into `milestone/1.9.0` (`feat(kept): Kept label layouts per medium (1.9.0 P5b, #551)`, `Closes #551`, the Decision section); wait for CI with `wait-pr.sh --request-codex`; fix every Codex and Copilot finding (Minor too); re-request after each fix.
- [ ] **Step 4:** after any rebase re-run Tasks 2 to 13 tests. Merge only on green CI, resolved findings and the maintainer's go. Tick every box of #551; close it only at 0 open boxes.

---

## Self-review notes (not tasks)

- **Spec coverage:** M1, M8 and the matrix (2, 5 to 9); M2, M10 and Spec 6 (2, 6); M3 and Spec 8 (11); M4, M9 and 9.1 and 9.2 (12); M5 and Spec 7 (3); M6 and 9.4 (13, 16); M7 and 5.5 (1, 2, 5 to 10, 13, 16); M9 rule editor (12, 13, 17); 9.3 API and the layout-over-facts rule (4, 12, 13); 10 security (Review Focus 1, Task 19); 11 tests (every task); 12 mockups (1, 14); 14 ADRs (3, 11, 12, 19).
- **Order:** 2 gates everything; 4 gates 5 to 13 (every copy carries the facts); renderers 5 to 9 come **before** the print paths 10 and the QR checks 11, because their tests need rendered bitmaps; 12 keeps the tree green by moving the consumers of the removed fields with the registry; 13 completes the inbox and rules; 15 to 17 wait for the approved mockups (14); 18 and 19 last.
- **Decisions made by the plan** (spec stays approved in substance): QL 102 keeps the P4 label; the Tower is across also with Automatic; `snapshot_hash` ignores `kept`; the layout wins over the facts at print time; the webhook reads the loaded tape and refuses before it reserves, the deferred failure code is the fallback; the stacked QL 62 cap is 200 mm in the Kept renderer only; a stacked tape label is drawn upright and turned into the PT band (turn direction is a hardware check); Kept QR uses `build_box_qr` and `build_bare_qr`.
- **Counter-tests** name the layer that fires (distinct test or error code), per the package convention.
