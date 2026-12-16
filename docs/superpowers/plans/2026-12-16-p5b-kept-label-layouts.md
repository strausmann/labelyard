<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P5b Kept Label Layouts per Medium Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Print Kept labels in five styles, each side by side (QR left) or stacked (QR above), with the variant chosen automatically for the roll, tape or sheet cell and the direction chosen by the person, the code grouped like Kept, the QR holding the bare short code on 9 and 6 mm tape, and the print inbox select and the rule editor offering the styles instead of the generic layouts for Kept.

**Architecture:** A pure table in `backend/app/integrations/kept/styles.py` maps (style, direction, kind, medium) to one variant with a fixed fallback; the direction is the existing `LabelOrientation` (`across` stacked, `along` side by side). A new content type `kept_label` carries the item's facts (`KeptFacts`); a renderer package `backend/app/services/kept_label/` draws the variant at render time, when the medium is known (the spool-label pattern). The settings default per kind becomes a style plus a direction (migrated, with the stored rules and defaults of source `kept`), the inbox gets a `kept_style` layout kind, and the select of a Kept line and the rule editor offer the styles and the direction instead of the generic list.

**Tech Stack:** FastAPI, pydantic, Pillow, `qrcode`, Alembic, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-p5b-kept-label-layouts-design.md` (approved 2026-12-16, with the mockups and the stacked addendum `ce06e65d`). "Spec 5.2" means its section 5.2. **Mockups:** `docs/designs/1.9.0/p5b-01-kept-label-layouts.html` (PR #550); the stacked addendum is Task 1; P5b-2 to P5b-5 are made in Task 13. **Issue:** [#551](https://github.com/strausmann/labelyard/issues/551). **Builds on:** P4 Kept part (`c7e8ba8f`) and P5a (`1033543b`), both on `milestone/1.9.0`.

## Global Constraints

- Branch `feat/1.9.0-p5b` off `milestone/1.9.0`; PR targets `milestone/1.9.0`. Spec and plan stay on `docs/1.9.0-kept-layout-mockups` (PR #550) until it merges.
- Decision labels: ADRs, register rows and code comments cite only public register labels, **D80 to D82** for P5b. A code comment cites a label only in a commit whose register row exists (`test_every_code_label_is_registered`).
- ADR numbers **0089 / D80** (style and direction per kind, variant per medium; Task 11), **0090 / D81** (QR content per medium, supersedes 0088; Task 5), **0091 / D82** (full place path; Task 3). Free on 2026-12-16; re-check `docs/decisions/`, the README index and open PRs before each (P4 holds 0079, 0080, 0082 to 0084 in reserve). Owner side writes each ADR inside its task from `docs/decisions/_template.md`: English, one decision, about one screen, only `Supersedes`/`Related`; index row and `register.md` row; guards `tests/unit/test_adr_index.py`, `tests/unit/test_decision_register.py`. ADR 0088's text is never edited: only its header (`Superseded by 0090`) and its index and register status.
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
- The 6-phase security audit runs once at the 1.9.0 release, with this package's renderer input handling on its list.

## Review Focus

1. A name of one very long word, 10 000 characters, control characters, an emoji and a right-to-left name on every variant, side by side and stacked: the QR never shrinks, nothing is drawn outside the printable area, the label still prints (Tasks 6 to 10).
2. A thing outside any place (path `[location, "Unplaced"]`), a place with an empty path, a container without brand and model: fewer lines, no empty bar, no "In" prefix (Tasks 3, 6 to 9).
3. A Kept label printed on 9 or 6 mm tape with **no web address configured** prints with the bare code; the same label on 12 mm tape answers `web_address_required` (Task 5).
4. A stored layout the new code does not know: an old line with `{"kind": "content_type", ...}`, a `kept_style` with an unknown style or direction, an unknown medium width: the old layout prints as stored, the unknown value is refused with 422, an unknown width falls to the plain label (Tasks 2, 12).
5. Across asked on 12 mm tape, on QL 29 with a style other than Tower, on a sheet cell where the turned label does not fit; Tower asked as along: the resolution of Spec 5.5, the variant, the direction note and the reason reach the answer and the UI (Tasks 2, 9, 10, 12, 15).
6. A rule, a default and a parked line created before the migration: the rules and the default print in the Kept style, the parked line prints as it was created (Tasks 11, 12).

---

### Task 1: Mockup addendum: the stacked form of each style (docs only) (done: `ce06e65d`, approved 2026-12-16)

**Files:**
- Modify: `docs/designs/1.9.0/p5b-01-kept-label-layouts.html` (a new view `stacked`), `docs/designs/1.9.0/src/pages/p5b-01.mjs`, `docs/designs/1.9.0/src/p5blib.mjs` (stacked helpers), `docs/designs/1.9.0/README.md`
- Create: `docs/designs/1.9.0/png/p5b-01-kept-label-layouts-stacked-1280-light.png`

- [x] **Step 1:** Add the view `stacked` to the page: one stacked example per style (Kept style, Name first, Headline, Kind bar, Tower), thing, container and place, on **QL 62 across** (62 mm wide, length follows the content, 12 dots/module for the QR on top as the Tower) and on **PT 24 mm** (128 dots across the tape, QR 4 dots/module across, content below, length follows the content), each with the QR module size, smallest text and verdict line the page already prints, using the arrangement table of Spec 5.2. Mark the status Calculated; add a note that the stacked forms of 18 mm tape and QL 29 follow the same drawing (QL 29 only for the Tower).
- [x] **Step 2:** Rebuild and shoot (`node ../docs/designs/1.9.0/src/build.mjs`, `shoot.mjs`, `python3 -I ../docs/designs/1.9.0/src/quantize.py`), `sh docs/designs/1.9.0/src/leakcheck.sh`.
- [x] **Step 3:** Commit `docs(design): stacked Kept label forms per style on QL 62 and PT 24 (1.9.0 P5b, #551)`; approved together with the spec on 2026-12-16; Tasks 8 and 9 no longer wait.

---

### Task 2: The style table and `resolve_variant` (pure)

**Files:**
- Create: `backend/app/integrations/kept/styles.py`, `backend/tests/unit/integrations/test_kept_styles.py`
- Modify: `backend/app/integrations/kept/codes.py` (docstring pointer to Kept's `printedCode`, Spec 6; `printed_code` unchanged)

**Interfaces:**
- Produces: `class KeptStyle(StrEnum)`: `KEPT="kept"`, `NAME_FIRST="name_first"`, `HEADLINE="headline"`, `KIND_BAR="kind_bar"`, `TOWER="tower"`; `@dataclass(frozen=True) class Medium`: `kind: Literal["ql","pt","cell"]`, `width_mm: int | None`, `cell_w_hmm: int | None`, `cell_h_hmm: int | None`; `@dataclass(frozen=True) class Variant`: `id: str`, `style: KeptStyle`, `direction: LabelOrientation`, `arrangement: Literal["side_by_side","stacked"]`, `lines: int`, `qr: Literal["address","short_code","none"]`, `fallback_from: KeptStyle | None`, `direction_note: str | None`; `def resolve_variant(style: KeptStyle, direction: LabelOrientation | None, kind: Kind, medium: Medium) -> Variant` (`None` = the medium's default of Spec 5.1: QL 62 and 102 automatic, i.e. today's `kept_compact`; every other medium along); `def available_directions(style: KeptStyle, medium: Medium) -> dict[LabelOrientation, str | None]` (reason key where not available, `None` where it is); `def shown_code(code: str) -> str` (3 + 3 around an ASCII hyphen; other lengths unchanged; docstring cites Kept's source, commit `75dda89`).
- Consumes: `Kind` from `lines.py`, `LabelOrientation` from `schemas/label_layout.py`.

- [ ] **Step 1: Write the failing tests.** `test_every_medium_resolves_for_every_style_direction_and_kind` (grid: QL 62, 29, PT 24, 18, 12, 9, 6, 4 (3.5 mm), cells 70 x 36, 66.7 x 25.4, 45.7 x 25.4, 38.1 x 21.2, 25.4 x 10, 63.5 x 88.9; never raises), `test_the_rows_of_spec_5_2_are_pinned_by_id` (one assert per row of both tables), `test_a_style_without_a_form_falls_back_inside_the_direction` (Tower on QL 62 along gives `kept_large` with `fallback_from == KeptStyle.TOWER`; Name first on QL 62 across gives `headline`; Kind bar on QL 29 along gives `kept_ql29`), `test_a_direction_without_any_variant_uses_the_other_direction_and_says_so` (across on 12 mm tape gives the along variant and a `direction_note`; across with Kept style on QL 29 gives along), `test_tower_is_stacked_and_across`, `test_qr_content_follows_the_tape_width` (`short_code` on 9 and 6, `address` on 12 and up, QL and cells, `none` on 3.5 and `text_only_9`), `test_available_directions_name_the_reason` (12 mm tape across: reason key; 24 mm across: available), `test_cell_thresholds` (three lines from 25 mm, two from 21, QR and code from 10; below 10 raises `VariantUnavailable`), `test_across_in_a_cell_picks_the_variant_for_the_swapped_canvas` (a 63.5 x 88.9 cell across gives a side-by-side variant; a 70 x 36 cell across is unavailable), `test_shown_code_groups_three_and_three_like_kept` (`shown_code("K7D2QX") == "K7D-2QX"`; `"AB"` unchanged; no U+2011 in the result), `test_no_variant_breaks_the_print_rules` (dots per module at least 2, or 1 only where Spec 5.2 marks the print test; text at least 2.5 mm).
- [ ] **Step 2: Run** `cd backend && pytest tests/unit/integrations/test_kept_styles.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `styles.py` with the table as module-level data (one tuple per row of Spec 5.2: `id`, medium match, direction, arrangement, lines, qr mode, text mm, dots/module) and `resolve_variant` as a lookup with the fallback of Spec 5.3 (requested style, neighbour, `kept`, `name_first`, `tower`, plain; then the other direction); `VariantUnavailable(ValueError)` below 10 mm.
- [ ] **Step 4: Run** the file. Expected: PASS. Counter-tests: remove the neighbour step: the Name-first-on-QL-62 test fails; return `address` on 9 mm: the QR-content test fails; drop the direction fallback: the 12 mm across test fails.
- [ ] **Step 5: Commit** `feat(kept): the style table and the automatic variant choice (1.9.0 P5b, #551)`.

---

### Task 3: The full place path and the lines (M5) and ADR 0091

**Files:**
- Modify: `backend/app/integrations/kept/lines.py` (`thing_lines`: line 2 is the joined path; `_SECOND_LINE_SOURCE["thing"]` becomes `place_path`; `in_place` is removed), `backend/app/integrations/kept/label.py` (`kept_lines` passes the steps), `docs/decisions/0091-a-kept-label-shows-the-full-place-path.md`, `docs/decisions/README.md`, `docs/decisions/register.md`
- Modify tests: `backend/tests/unit/integrations/test_kept_lines.py`, `test_kept_label.py`, `test_kept_label_builder.py`, `test_kept_plugin.py` (every `In <step>` expectation)
- Create: `backend/app/integrations/kept/path.py` with `def fit_path(steps: Sequence[str], measure: Callable[[str], int], max_width: int, *, last_steps: int | None = None) -> str`
- Test: `backend/tests/unit/integrations/test_kept_path.py`

**Interfaces:**
- Produces: `fit_path(...)` cuts at the **front** with `…` so the last steps stay (`UG › Büro › Regal 2 › Fach 3` becomes `… › Regal 2 › Fach 3`); `last_steps=2` keeps only the last two steps first (Spec 7, B4).

- [ ] **Step 1: Write the failing tests.** `test_a_thing_label_shows_the_full_path_without_the_location` (`["Home", "UG", "Büro"]` gives `UG › Büro`), `test_a_thing_outside_any_place_has_two_lines`, `test_the_in_prefix_is_gone`, `test_fit_path_cuts_at_the_front_and_keeps_the_last_steps`, `test_fit_path_last_two_steps`, `test_fit_path_never_returns_more_than_max_width` (fake measure), `test_a_single_step_longer_than_the_line_is_cut_inside_the_step`.
- [ ] **Step 2: Run** the three files. Expected: FAIL.
- [ ] **Step 3: Implement** `fit_path` and the `thing_lines` change; update the P4 tests to the new form (the old `In X` assertions are replaced, not deleted).
- [ ] **Step 4: Run.** PASS. Counter-test: restore the `In ` prefix: the first new test fails.
- [ ] **Step 5: ADR 0091 / D82** (owner side, the same commit): the full place path is the thing line, Kept's form; supersedes the P4 rule "In <last step>" (approved mockup p4-06 for things). Index and register rows.
- [ ] **Step 6: Commit** `feat(kept): a thing label shows the full place path (1.9.0 P5b, #551)`.

---

### Task 4: The `kept_label` content type, `KeptFacts` and the builder

**Files:**
- Modify: `backend/app/schemas/content_type.py` (`ContentType.KEPT_LABEL = "kept_label"`; `has_qr` true for it), `backend/app/schemas/label_data.py` (`KeptFacts`, optional `kept` on `LabelData`, `LabelDefaults` gains `style: str`), `backend/app/schemas/print_request.py` (`RawLabelData.kept`), `backend/app/integrations/kept/label.py`, `backend/app/integrations/kept/plugin.py`
- Test: `backend/tests/unit/integrations/test_kept_label_facts.py`, `backend/tests/unit/schemas/test_kept_label_content_type.py`

**Interfaces:**
- Produces: `class KeptFacts(BaseModel)` frozen, `extra="forbid"`: `kind: Literal["container","place","thing"]`, `code: str` (6 characters, validated by `fold_short_code`), `name: str` (at most `LINE_MAX`), `place_path: tuple[str, ...]` (at most `PATH_MAX` steps), `brand_model: str | None`, `style: KeptStyle`, `orientation: LabelOrientation | None`; `def build_kept_facts(kind, *, name, brand, model, place_path, code, style, orientation) -> KeptFacts`; `build_kept_label(kind, lines, *, qr_payload, kept: KeptFacts | None = None)` stays for the generic types and legacy lines (B8).
- Consumes: `KeptStyle` (Task 2), `place_path_of`, `container_lines` cleaning (Task 3).

- [ ] **Step 1: Write the failing tests.** `test_facts_of_the_three_kinds_equal_the_lookup_and_the_webhook` (same item through `KeptPlugin.lookup` on the `fake_kept` helper and through `label_from_payload`), `test_container_facts_clean_the_brand_and_model_like_p4`, `test_facts_refuse_a_bad_code_and_unknown_fields`, `test_a_name_is_bounded_and_stripped_of_control_characters`, `test_kept_label_needs_qr_payload_and_kept_facts`, `test_has_qr_for_kept_label`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** The webhook and the lookup call `build_kept_facts`; they set `content_type="kept_label"` unless a stored line names a generic content type (Task 12).
- [ ] **Step 4: Run** these files plus `test_kept_label.py`, `test_kept_plugin.py`. PASS. Counter-test: build the facts in the plugin and the webhook separately: the equality test fails.
- [ ] **Step 5: Commit** `feat(kept): the kept_label content type carries the item's facts (1.9.0 P5b, #551)`.

---

### Task 5: The QR content per medium and ADR 0090

**Files:**
- Modify: `backend/app/integrations/kept/label.py` (`qr_payload_for(variant, code, settings) -> str | None`, `needs_web_address(variant) -> bool`), `backend/app/inbox/kept_execute.py` (the prepare-stage check), `docs/decisions/0088-*.md` (header only), `docs/decisions/0090-the-qr-of-a-kept-label-follows-the-medium.md`, README and register
- Test: `backend/tests/unit/integrations/test_kept_qr_content.py`, `backend/tests/integration/test_kept_print_without_web_address.py`

**Interfaces:**
- Produces: `qr_payload_for`: `"address"` gives `stored_code_link("kept", code, store)`, `"short_code"` gives the folded 6-character code, `"none"` gives `None`; `needs_web_address` is true only for `qr == "address"`.
- Consumes: `Variant` (Task 2), `fold_short_code`.

- [ ] **Step 1: Write the failing tests.** `test_the_bare_code_is_the_six_character_code_and_encodes_as_version_1` (decode from the rendered QR once Task 7 exists; here from `qrcode` directly), `test_9_mm_tape_prints_without_a_web_address`, `test_12_mm_tape_without_a_web_address_answers_web_address_required` (the error code of ADR 0088, unchanged), `test_the_payload_label_url_is_never_used`, `test_a_bare_code_is_never_caller_text`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** The executor's prepare stage asks `needs_web_address(resolve_variant(...))` for roll and tape targets; page printers keep the deferred sheet check (ADR 0088 rule 2).
- [ ] **Step 4: Run.** PASS. Counter-test: make `needs_web_address` always true: the 9 mm test fails with `web_address_required`.
- [ ] **Step 5: ADR 0090 / D81** (owner side): **Supersedes 0088**, restated completely; only the header of 0088 changes (`Status: Superseded by 0090`, `Superseded by`); index and register rows of both; Related 0033, 0071, 0081.
- [ ] **Step 6: Commit** `feat(kept): the QR holds the bare short code on 9 and 6 mm tape (1.9.0 P5b, #551)`.

---

### Task 6: The renderer foundation and the side-by-side Kept style on QL rolls

**Files:**
- Create: `backend/app/services/kept_label/__init__.py`, `draw.py` (QR box with whole-dot modules, bold code, name wrap to N lines with `…`, front-cut path, width measuring, arrangement helpers), `ql.py`, `backend/tests/unit/services/kept_label/__init__.py`, `test_ql.py`, `conftest.py` (the mockup's invented items and the worst-case names)
- Modify: `backend/app/services/layout_engine.py` (dispatch `ContentType.KEPT_LABEL`), `backend/app/services/print_service.py` (`_resolve_layout_for`: a Kept label takes its direction from `resolve_variant`, as a spool label takes its tape's own, a requested direction the medium cannot print is replaced, never refused), `backend/app/services/ql_layout.py` (the variants' bands)

**Interfaces:**
- Produces: `def render_kept_label(facts: KeptFacts, qr_payload: str | None, medium: Medium) -> RenderedKept` where `RenderedKept(image: Image.Image, variant: Variant)` (the image as the backend expects it for the variant's direction); `def kept_label_direction(facts, medium) -> LabelOrientation`.
- Consumes: `LayoutEngine._build_qr_image`, `spool_label.font` helpers, QL 62 constants (696 dots, 300 dpi, 6 dots per module), Tasks 2 and 4.

- [ ] **Step 1: Write the failing tests** (`test_ql.py`): `test_kept_compact_is_62_wide_with_qr_at_6_dots_per_module` (image 696 px across, QR decodes to the address, 6 px modules, quiet zone 2 modules along the feed, length at most 50 mm), `test_kept_large_is_along_with_14_dots_per_module_and_its_length_follows_the_content` (a short and a long name give different lengths, up to 200 mm), `test_kept_ql29_fits_306_dots_at_8_dots_per_module`, `test_the_code_leads_bold_and_is_grouped` (a spy on `draw.text_line` receives `K7D-2QX`), `test_worst_case_names_never_shrink_the_qr_and_end_in_an_ellipsis`, `test_one_very_long_word_is_cut_inside_the_word`, `test_nothing_is_inked_outside_the_printable_width`, `test_a_requested_direction_the_medium_cannot_print_is_replaced_not_refused`.
- [ ] **Step 2: Run** `pytest tests/unit/services/kept_label/test_ql.py -q`. FAIL.
- [ ] **Step 3: Implement** the foundation and the side-by-side QL variants (geometry from the mockup page, Spec 5.2; text at least 2.7 mm em).
- [ ] **Step 4: Run.** PASS. Counter-test: size the QR box by the content: the worst-case test fails.
- [ ] **Step 5: Docs step:** a new table "Kept labels" in `docs/learnings/print-feasibility.md` with the QL variants and their status (Compact Printed 2026-11-09, the others Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Kept style on QL rolls (1.9.0 P5b, #551)`.

---

### Task 7: The side-by-side Kept style on P-touch tape

**Files:**
- Create: `backend/app/services/kept_label/tape.py`, `backend/tests/unit/services/kept_label/test_tape.py`
- Modify: `backend/app/services/kept_label/__init__.py` (dispatch)

**Interfaces:**
- Produces: variants `kept_tape` (24 and 18 mm, 3 lines, 4 and 3 dots/module), `kept_tape_12` (two or three lines), `kept_tape_9_short`, `text_only_9`, `one_line_short_6`, `text_only_3_5`.
- Consumes: Tasks 2, 5, 6; the narrow-tape helpers `spool_label.narrow` (QR as the general layouts draw it, text from the front on 3.5 mm).

- [ ] **Step 1: Write the failing tests:** per width the image height equals `TAPE_GEOMETRY[w].printable_px`; `test_9_mm_qr_decodes_to_the_bare_code_at_2_dots_per_module`; `test_6_mm_qr_is_version_1_at_1_dot_per_module_and_decodes`; `test_3_5_mm_has_no_qr_and_the_text_starts_at_the_front`; `test_12_mm_with_and_without_a_path_has_three_or_two_lines`; `test_18_and_24_mm_use_the_modules_of_spec_5_2`; `test_text_is_at_least_2_5_mm_em_on_every_tape`; `test_a_long_name_never_overflows_the_strip_height`; `test_the_code_in_every_tape_variant_uses_the_ascii_hyphen`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: draw the full address on 9 mm: the decode test fails with a different payload.
- [ ] **Step 5: Docs step:** tape rows in the print-feasibility table (9 mm and 6 mm short code **Decided**, 24 and 18 **Calculated**), plus "Open checks": the 6 mm one-dot QR and the 9 mm bare code read by Kept's scanner.
- [ ] **Step 6: Commit** `feat(kept): the Kept style on P-touch tape (1.9.0 P5b, #551)`.

---

### Task 8: Name first and Headline, side by side and stacked

**Files:**
- Create: `backend/app/services/kept_label/name_first.py`, `backend/tests/unit/services/kept_label/test_name_first.py`
- Modify: `backend/app/services/kept_label/__init__.py`

**Interfaces:**
- Produces: side by side `headline` (QL 62 across, name 7 mm on one or two lines, QR row below with code and path), `name_first_ql29` (90 x 29), `name_first_tape` (24, 18, 12 mm); stacked `headline_stacked` (QL 62 across: name on top, QR below, code and path last), `name_first_stacked_tape` (24 and 18 mm).
- Waits for the approved stacked addendum (Task 1) for the stacked forms.

- [ ] **Step 1: Write the failing tests:** `test_headline_length_follows_the_content` (one-line name gives a shorter label), `test_headline_name_is_the_tallest_text`, `test_name_first_ql29_is_306_dots_across_and_decodes`, `test_name_first_on_tape_fits_each_width`, `test_path_is_dropped_where_there_is_no_third_line`, `test_the_stacked_forms_put_the_name_on_top_and_the_qr_below` (position of the QR box below the name block), `test_stacked_tape_width_is_the_printable_width`, `test_worst_case_names`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** (reuses `draw.py`). **Step 4: Run.** PASS. Counter-test: let the name grow the QR row: the worst-case test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (all Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Name first and Headline styles (1.9.0 P5b, #551)`.

---

### Task 9: Kind bar, Tower and the stacked Kept style

**Files:**
- Create: `backend/app/services/kept_label/kind_bar.py`, `tower.py`, `stacked.py`, `symbols.py` (hexagon, pin, box drawn by `ImageDraw`), tests `test_kind_bar.py`, `test_tower.py`, `test_stacked.py`, `test_direction.py`
- Modify: `backend/app/services/kept_label/__init__.py`, `backend/app/services/ql_layout.py` (stacked variants are `across`; `ACROSS_MAX_LENGTH_PX` stays for the generic types, a new `KEPT_ACROSS_MAX_LENGTH_PX = ALONG_MAX_LENGTH_PX` (200 mm) is used by `kept_label` only)

**Interfaces:**
- Produces: `kind_bar` (QL 62 across, solid bar with the symbol and the white code, 6 dots/module), `kind_bar_stacked`, `kept_stacked` (QL 62 across, QR on top, 12 dots/module), `tower` (62 x 64), `tower_ql29` (29 x 44, last two path steps on one line), `kept_stacked_tape`, `kind_bar_stacked_tape`, `tower_tape` (24 and 18 mm: QR across the printable width, 4 and 3 dots/module); `symbol_for(kind) -> Callable[[ImageDraw.ImageDraw, tuple[int, int, int, int]], None]`.
- The stacked addendum (Task 1) is approved.

- [ ] **Step 1: Write the failing tests:** `test_the_three_kinds_have_three_different_symbols`, `test_the_kind_bar_is_a_solid_band_of_the_declared_height_and_the_code_is_white`, `test_tower_qr_is_centred_on_top_and_decodes`, `test_tower_on_ql29_keeps_the_last_two_steps_of_the_path`, `test_stacked_tape_qr_spans_the_printable_width_and_decodes_at_4_and_3_dots_per_module`, `test_across_on_12_mm_tape_is_replaced_by_along_and_says_so`, `test_every_style_has_a_stacked_form_on_ql62_and_tape_24` (the arrangement table of Spec 5.2), `test_the_direction_is_part_of_the_answer` (`Variant.direction`, `arrangement` for each row), `test_a_stacked_ql62_label_is_not_cut_at_50_mm_and_keeps_its_qr_size` (a container with a long name and path gives an image longer than 50 mm, at most 200 mm, the QR still 12 dots/module and decoding; beyond 200 mm the last line ends in an ellipsis), `test_other_content_types_keep_the_50_mm_across_cap` (a `qr_three_lines` label on QL 62 across is still cut at 50 mm).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-tests: ignore the direction: the stacked tests fail; leave the 50 mm cap on for `kept_label`: the not-cut test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (solid bar: print test; stacked and tower: Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Kind bar, Tower and stacked forms (1.9.0 P5b, #551)`.

---

### Task 10: Sheet cells, with the direction turned in the cell

**Files:**
- Modify: `backend/app/sheets/cell_render.py` (`map_content_type` keeps `KEPT_LABEL` and draws it without QR when `allow_qr` is false; a cell renderer for `KEPT_LABEL`), `backend/app/sheets/print_service.py` (`_drawn_content_type`, `allow_qr_for`), `backend/app/services/kept_label/cell.py`
- Test: `backend/tests/unit/sheets/test_kept_cell.py`, `backend/tests/unit/services/kept_label/test_cell.py`

**Interfaces:**
- Produces: `def render_kept_cell(facts: KeptFacts, qr_payload: str | None, cell_w_hmm: int, cell_h_hmm: int, direction: LabelOrientation | None, *, allow_qr: bool) -> Image.Image`; variants `kept_cell_3`, `kept_cell_2`, `qr_and_code`, `headline_cell`, `kind_bar_cell`, `tower_cell`; `across` renders for the swapped canvas and rotates by 90 degrees (Spec 5.4).

- [ ] **Step 1: Write the failing tests:** the cells of the mockup (A4 24-up 70 x 36 in the Kept style, Headline and Kind bar; Letter 30-up 66.7 x 25.4; A4 40-up 45.7 x 25.4; A4 65-up 38.1 x 21.2 two lines; 189-up 25.4 x 10 QR and code; portrait 63.5 x 88.9 tower), one decode assertion each; `test_a_cell_without_qr_draws_text_only_and_needs_no_web_address`; `test_a_cell_below_10_mm_is_refused_by_check_item_fits`; `test_the_variant_follows_the_cell_not_a_name` (a custom 50 x 30 cell gets `kept_cell_3`); `test_across_in_a_portrait_cell_draws_a_side_by_side_label_turned`; `test_across_in_a_landscape_cell_that_is_too_small_is_unavailable_and_falls_back_to_along`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the existing sheet tests (unchanged). PASS. Counter-test: choose by sheet name: the custom-cell test fails.
- [ ] **Step 5: Docs step:** sheet rows in the print-feasibility table.
- [ ] **Step 6: Commit** `feat(kept): Kept labels on sheet cells (1.9.0 P5b, #551)`.

---

### Task 11: Settings keys, the migration (settings, rules, defaults) and ADR 0089

**Files:**
- Modify: `backend/app/settings_store/registry.py` (new `style` per kind; `orientation` gets `auto` as a choice and default; `content_type`, `layout_preset`, `KEPT_LABEL_PRESETS` removed), `backend/app/integrations/kept/label.py` (`label_defaults_for` reads style and direction)
- Create: `backend/alembic/versions/2026_12_16_0001-<rev>_kept_label_style.py` (revision after the head at implementation time), `backend/tests/unit/test_kept_label_style_migration.py`, `docs/decisions/0089-a-kept-labels-style-and-direction-are-set-per-kind-and-the-variant-follows-the-medium.md`, README and register

**Interfaces:**
- Produces: setting keys `integrations.kept.label.<kind>.style` (default `kept`) and `.orientation` (`auto|across|along`, default `auto`); `def kept_style_of(store, kind) -> tuple[KeptStyle, LabelOrientation | None]`.

- [ ] **Step 1: Write the failing tests.** Migration (frozen copy, imports nothing from `app`): `test_a_stored_content_type_becomes_style_kept`, `test_layout_preset_rows_are_deleted`, `test_a_stored_orientation_is_kept`, `test_a_kind_without_stored_rows_gets_no_row`, `test_kept_rules_and_the_kept_default_with_a_content_type_layout_become_kept_style`, `test_rules_of_other_sources_are_untouched`, `test_parked_lines_keep_their_layout_and_fields`, `test_downgrade_restores_content_type_and_preset_from_the_defaults`, `test_the_migration_equals_the_table_in_the_spec`; settings: `test_defaults_are_kept_and_auto`, `test_an_unknown_style_is_refused_422`, `test_the_old_keys_are_gone_from_the_registry`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** the changed files plus the settings registry tests. PASS. Counter-test: skip the rule rewrite: the rules test fails.
- [ ] **Step 5: ADR 0089 / D80** (owner side): style and direction per kind, variant per medium by a pure function with a fixed fallback; the per-kind content type and preset replaced; the rule layouts and defaults of source `kept` migrated; Related 0071, 0081, 0087. Index and register.
- [ ] **Step 6: Docs step:** the Kept settings text in `website/src/content/docs/integrations/kept.md` (en and de) and any `docs/site` page naming the old fields.
- [ ] **Step 7: Commit** `feat(kept): the label format per kind is a style and a direction (1.9.0 P5b, #551)`.

---

### Task 12: Server wiring, the `kept_style` layout kind and the inbox API

**Files:**
- Modify: `backend/app/inbox/layouts.py` (register `kept_style`: `{style, orientation?}`; unknown values `422 invalid_request`), `backend/app/inbox/sources.py` (`RuleSource.layout_kind`, `kept` is `kept_style`, the generic content types are gone for Kept; `_kept_preview`), `backend/app/integrations/kept/label.py` (`decision_content_type` returns `kept_label` for a Kept decision without a layout or with a `kept_style`; a stored generic layout still prints as stored), `backend/app/inbox/kept_execute.py`, `backend/app/inbox/rule_tester.py`, `backend/app/api/routes/inbox_*.py` (the layouts offered per source; the resolved variant and the available directions with reasons in the check and preview answers), `backend/app/api/routes/lookup*.py`
- Test: `backend/tests/unit/inbox/test_kept_style_layout.py`, `backend/tests/integration/test_kept_style_end_to_end.py`

**Interfaces:**
- Produces: layout `{"kind": "kept_style", "style": <KeptStyle>, "orientation": "across"|"along"}`; the offered layouts of a Kept line are the five styles; the answers carry `variant: {id, style, direction, arrangement, fallback_from, direction_note}` and `directions: {across: reason|null, along: reason|null}`.
- Consumes: Tasks 2, 4, 5, 6 to 10, 11.

- [ ] **Step 1: Write the failing tests:** `test_the_select_of_a_kept_line_offers_the_five_styles_and_no_generic_layout`, `test_the_rule_source_kept_offers_only_styles`, `test_another_source_still_offers_its_generic_layouts`, `test_a_line_with_a_stored_generic_layout_still_prints_as_stored`, `test_kept_style_unknown_value_is_422`, `test_lookup_webhook_tester_and_cart_print_the_same_label_for_the_same_item` (one fixture, four entry points, equal rendered bytes), `test_a_decision_without_a_layout_uses_the_kinds_style_and_direction`, `test_a_stored_direction_the_medium_cannot_print_prints_the_other_and_says_so`, `test_the_preview_names_the_variant_and_the_available_directions`, `test_the_p5a_webhook_tests_still_pass_for_the_kept_rule_source` (the P5a Kept tests, with the content type expectations replaced by the style).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the P5a Kept tests. PASS. Counter-test: build the label per entry point separately: the equal-bytes test fails.
- [ ] **Step 5: Regenerate** `frontend/src/api/schema.gen.ts` and `website/openapi/labelyard.json`; commit with the task.
- [ ] **Step 6: Commit** `feat(kept): the inbox and the rules offer Kept styles and a direction, one builder everywhere (1.9.0 P5b, #551)`.

---

### Task 13: Mockups P5b-2 to P5b-5 for approval (no product code)

**Files:**
- Create: `docs/designs/1.9.0/p5b-02-kept-settings-style.html`, `p5b-03-kept-print-dialog.html`, `p5b-04-kept-inbox-select.html`, `p5b-05-kept-rule-editor.html`, PNGs under `docs/designs/1.9.0/png/`
- Modify: `docs/designs/1.9.0/src/pages/` (one module per page), `docs/designs/1.9.0/README.md`

- [ ] **Step 1:** Load the design skills. Build the four pages in the style of the P5a mockups, 1280 and 390 px, 390 x 500 with the keyboard, light and dark: P5b-2 settings (five style cards per kind, the preview for the active printer's medium, the direction Automatic, Across, Along, copies); P5b-3 print dialog (style, resolved variant, direction note, the `short_code_qr` note on 9 and 6 mm); P5b-4 inbox select (five styles, the direction control in every state of Spec 5.5: Tower fixed, tape 12 mm and below Across disabled with its reason, QL 29, a cell turned too small, hidden for die-cut, the "Previous layout" entry); P5b-5 rule editor (the five styles and the direction, no generic layouts).
- [ ] **Step 2:** Rebuild and shoot, `sh docs/designs/1.9.0/src/leakcheck.sh`.
- [ ] **Step 3:** Commit `docs(design): Kept style settings, dialog, inbox select, rule editor mockups (1.9.0 P5b, #551)`; ask the maintainer for approval; Tasks 14 to 16 wait for it.

---

### Task 14: Settings UI (style and direction per kind)

**Files:**
- Modify/Create under `frontend/src/features/settings/integrations/` (the Kept label format block), `frontend/src/features/lookup/keptDefaults.ts`, `LayoutChoice.tsx` for Kept items; Lingui catalogs
- Test: `frontend/src/features/settings/integrations/KeptLabelStyle.test.tsx`, `frontend/e2e/kept-label-style.spec.ts`

**Interfaces:** Consumes the settings keys and `label_defaults` of Tasks 11 and 12 from `schema.gen.ts`; no rule in the client (the variant and the available directions come from the server).

- [ ] **Step 1: Write the failing tests:** the five cards per kind render in the fixed order; choosing one saves `style`; the direction select saves `orientation` with the options Automatic, Across, Along; the preview comes from the preview route; a failed save shows an error and no stale selection; with the keyboard open on 390 x 500 the field and the primary button stay in view.
- [ ] **Step 2: Run** `pnpm -C frontend test KeptLabelStyle`. FAIL. **Step 3: Implement** to the approved P5b-2. **Step 4: Run** plus `pnpm -C frontend lint typecheck`. PASS. Counter-test: render the old fields: the test for their absence fails.
- [ ] **Step 5: Commit** `feat(ui): the Kept label format per kind is a style and a direction (1.9.0 P5b, #551)`.

---

### Task 15: Inbox select and print dialog (styles and direction)

**Files:**
- Modify: `frontend/src/features/inbox/` (the layout select of a Kept line: five styles, the direction control, the read-only "Previous layout" entry), `frontend/src/features/lookup/ItemView.tsx`, `LabelSources.tsx` (sources without `in_place`), `ItemPreview.tsx`
- Test: `frontend/src/features/inbox/KeptLayoutSelect.test.tsx`, `CartLayout.test.tsx` (extended), `frontend/e2e/kept-inbox-select.spec.ts`

- [ ] **Step 1: Write the failing tests:** a Kept line lists the five styles and none of the six generic layouts; another source's line lists its own; choosing Tower fixes Across and disables Along with the reason; across on 12 mm tape is disabled with the server's reason; on QL 29 Across is enabled for the Tower only; a turned cell too small disables Across; the control is hidden for a die-cut medium; an old line shows "Previous layout" and keeps it until a style is chosen; the saved layout is `{"kind": "kept_style", ...}`; the preview shows the variant, its arrangement and the direction note from the server.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-3 and P5b-4. **Step 4: Run** the changed tests plus the new Playwright spec. PASS. Counter-test: enable Along for Tower: the control test fails.
- [ ] **Step 5: Commit** `feat(ui): a Kept line chooses a style and a direction (1.9.0 P5b, #551)`.

---

### Task 16: Rule editor and tester

**Files:**
- Modify: `frontend/src/features/settings/rules/` (the Kept decision's layout field offers only the five styles and the direction), tests `RuleTester.kept.test.tsx`, `RuleEditor.kept.test.tsx`

- [ ] **Step 1: Write the failing tests:** a Kept decision offers the five styles and the direction and no generic content type; a migrated rule shows the Kept style; the tester shows the winning decision's variant, direction and note; other sources are unchanged.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-5. **Step 4: Run.** PASS. Counter-test: drop the variant line: the tester test fails.
- [ ] **Step 5: Commit** `feat(ui): Kept rule decisions name a style and a direction (1.9.0 P5b, #551)`.

---

### Task 17: Docs, hardware check and the end of the package

**Files:**
- Modify: `website/src/content/docs/integrations/kept.md` and `de/integrations/kept.md` (styles, side by side and stacked, the direction per medium and what the UI shows where one is not possible, the bare code on narrow tape and what it means for a phone camera, the full place path), `backend/app/integrations/kept/README.md`, `README.md` (one line), `docs/learnings/print-feasibility.md` (after the maintainer's report), `docs/site` pages naming the old settings
- Test: `pnpm -C website build`, `pnpm -C website check:openapi`, `sh docs/designs/1.9.0/src/leakcheck.sh`

- [ ] **Step 1: Docs (en, de)** from Spec 5 to 9; the two tables of Spec 5.2; what an update changes (the label looks different, stored values and rules migrated, old lines keep their layout).
- [ ] **Step 2: Hardware.** Ask the maintainer to print on one QL 62 (Kept compact, Kept large, one stacked, Kind bar, Tower), one P-touch (24 or 18 mm side by side and stacked, 9 and 6 mm with the bare code: does Kept's scanner read it), one label sheet (24-up, 65-up, 189-up, one turned). Record each result (invented names, size, result) in `docs/learnings/print-feasibility.md` and move "Calculated" rows to "Printed" or mark them not recommended; fix the spec table in the same commit if a print refutes it. The builder never fakes a print.
- [ ] **Step 3:** `pnpm -C website build`, the leak check; commit `docs(kept): label styles per medium (1.9.0 P5b, #551)`.

---

### Task 18: ADR reconciliation and ship gate

**Files:**
- Modify: whatever the reviews find; this plan's checkboxes; `docs/decisions/` rows if an ADR is missing

- [ ] **Step 1: ADR reconciliation** (milestone rule): table Decision, Source, Record, Status for M1 to M10 and B1 to B9 of the spec; 0089, 0090 and 0091 `Accepted`; 0088 shows `Superseded by 0090`; no merged ADR edited in its text; the table goes into the PR description.
- [ ] **Step 2: Whole-branch review** on the most capable model with the repository and the four lenses (`code-review-lenses.md`): Taint (Kept text and the code reaching a QR or a log), Outcome (render each variant of both tables, decode, compare with the spec), unchanged dependencies (`LayoutEngine` dispatch, `resolve_layout`, the sheet pipeline, `accept_deferred_job`, the P5a webhook), Runtime/temporal (the migration order with P5a data, a QR built before the web address is set, a direction chosen before the medium changes). Run the self-sweep of "later" promises (`grep` the repo for `noch nicht`, `not yet`, `P5b`, `In <`) and fix every stale statement.
- [ ] **Step 3:** open the PR into `milestone/1.9.0` (`feat(kept): Kept label layouts per medium (1.9.0 P5b, #551)`, `Closes #551`, the Decision section); wait for CI with `wait-pr.sh --request-codex`; fix every Codex and Copilot finding (Minor too); re-request after each fix.
- [ ] **Step 4:** after any rebase re-run Tasks 2 to 12 tests. Merge only on green CI, resolved findings and the maintainer's go. Tick every box of #551; close it only at 0 open boxes.

---

## Self-review notes (not tasks)

- **Spec coverage:** M1, M8 and the matrix (2, 6 to 10); M2, M10 and Spec 6 (2, 7); M3 and Spec 8 (5, 7); M4, M9 and 9.1 and 9.2 (11); M5 and Spec 7 (3); M6 and 9.4 (12, 15); M7 and 5.5 (1, 2, 6 to 10, 12, 15); M9 rule editor (11, 12, 16); 9.3 API (4, 11, 12); 10 security (Review Focus 1, Task 18); 11 tests (every task); 12 mockups (1, 13); 14 ADRs (3, 5, 11, 18).
- **Dependencies:** 2 gates 4 to 12; 4 gates 6 to 10; 5 needs 2 and 4; 8 and 9 need the approved stacked addendum (1); 11 and 12 need 4 and 5; 14 to 16 need 13 approved; 17 and 18 last.
- **Proposals now decided** (Spec 16, approved 2026-12-16): the mapping of side by side to `along` and stacked to `across`, the Automatic default of QL 62, the turn of a sheet cell, the stacked forms, the path form of the non-Kept styles, the cell thresholds, and the raised across cap for Kept labels (Task 9). Known and accepted: in-word wrapping on PT 24 and 18 mm, Name first and Headline identical there.
- **Counter-tests** name the layer that fires (distinct test or error code), per the package convention.
