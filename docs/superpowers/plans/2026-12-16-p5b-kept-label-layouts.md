<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P5b Kept Label Layouts per Medium Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Print Kept labels in the Kept style and four more styles, with the variant chosen automatically for the roll, tape or sheet cell, the code grouped like Kept, the QR holding the bare short code on 9 and 6 mm tape, and the print inbox select of a Kept line offering the styles and landscape or portrait.

**Architecture:** A pure table in `backend/app/integrations/kept/styles.py` maps (style, orientation, kind, medium) to one variant with a fixed fallback. A new content type `kept_label` carries the item's facts (`KeptFacts`); a renderer package `backend/app/services/kept_label/` draws the variant at render time, when the medium is known (the spool-label pattern). The settings default per kind becomes a style plus a QL 62 size (migrated), the inbox gets a `kept_style` layout kind, and the UI offers styles instead of the generic list for Kept lines.

**Tech Stack:** FastAPI, pydantic, Pillow, `qrcode`, Alembic, pytest; React 19, TanStack Router/Query, Lingui 6, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-p5b-kept-label-layouts-design.md` (pending approval). "Spec 5.2" means its section 5.2. **Mockups:** `docs/designs/1.9.0/p5b-01-kept-label-layouts.html` (PR #550); P5b-2 to P5b-5 are made in Task 12. **Issue:** [#551](https://github.com/strausmann/labelyard/issues/551). **Builds on:** P4 Kept part (`c7e8ba8f`) and P5a (`1033543b`), both on `milestone/1.9.0`.

## Global Constraints

- Branch `feat/1.9.0-p5b` off `milestone/1.9.0`; PR targets `milestone/1.9.0`. Spec and plan stay on `docs/1.9.0-kept-layout-mockups` (PR #550) until it merges.
- Decision labels: ADRs, register rows and code comments cite only public register labels, **D80 to D82** for P5b. A code comment cites a label only in a commit whose register row exists (`test_every_code_label_is_registered`).
- ADR numbers **0089 / D80** (style per kind, variant per medium; Task 10), **0090 / D81** (QR content per medium, supersedes 0088; Task 4), **0091 / D82** (full place path; Task 2). Free on 2026-12-16; re-check `docs/decisions/`, the README index and open PRs before each (P4 holds 0079, 0080, 0082 to 0084 in reserve). Owner side writes each ADR inside its task from `docs/decisions/_template.md`: English, one decision, about one screen, only `Supersedes`/`Related`; index row and `register.md` row; guards `tests/unit/test_adr_index.py`, `tests/unit/test_decision_register.py`. ADR 0088's text is never edited: only its header (`Superseded by 0090`) and its index and register status.
- Print rules from `docs/learnings/print-feasibility.md` are hard: at least 1 whole dot per QR module (2 where the table says so), smallest text 2.5 mm em, text fonts as named there; no QR of the full address on 6 mm, 3.5 mm tape, and none on 9 mm (Spec 5.2).
- Every review finding (Critical, Important AND Minor) is fixed in the fix round of its task; no collect or triage issues. Tick every box of #551 as soon as it is done; 0 open before closing: `gh issue view 551 --repo strausmann/labelyard --json body -q '[.body|scan("- \\[ \\]")]|length'`.
- Locally only lint, format, type check, the changed or new test files and counter-tests; the full suite runs in CI. New code carries its own tests (Codecov patch coverage); no whitelist entries.
- Every new file starts with the SPDX header of its neighbours; English prose; app strings get `de` and `en` (`pnpm i18n:extract`, fill `de`, `pnpm i18n:compile --strict`).
- Commit author `projects@strausmann.ch`; no Claude trailers; Conventional Commits with `(1.9.0 P5b, #551)`; explicit paths, never `git add -A`; read `git status --short` before every commit; never add files under `.superpowers`.
- No real data: invented names and codes only (the mockup's), hosts `*.example.invalid`. Run `sh docs/designs/1.9.0/src/leakcheck.sh` on docs.
- After every API change regenerate `frontend/src/api/schema.gen.ts` and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`) and commit both with the task.
- Each regression test runs once against the unfixed code (counter-test); the commit body names the layer that fired.
- Render tests decode the QR from the rendered bitmap and compare with the expected payload; they never compare pixels to a golden image of a font.
- Values copied from the spec: Kept grouping 3 + 3 (`K7D-2QX` printed with ASCII hyphen, B3); QR version 1 holds the 6-character code; `LINE_MAX` 60, `PATH_MAX` 12, `TEXT_MAX` 200 unchanged; cell thresholds of Spec 5.4 (25 mm, 21 mm, 10 mm, 70 x 36, 60 x 80); QL 62 sizes `small` 62 x 15, `standard` 62 x 20, `large` 90 x 62.
- UI tasks load `taste-skill:design-taste-frontend`, `emil-design-eng`, `mobile-native` first, abnahme with `impeccable:impeccable`; every field is checked with the on-screen keyboard open on a 390 px short viewport. UI tasks start only after the P5b-2 to P5b-5 mockups are approved (D25).
- The 6-phase security audit runs once at the 1.9.0 release, with this package's renderer input handling on its list.

## Review Focus

1. A name of one very long word, 10 000 characters, control characters, an emoji and a right-to-left name on every variant: the QR never shrinks, nothing is drawn outside the printable area, the label still prints (Tasks 5 to 9).
2. A thing outside any place (path `[location, "Unplaced"]`), a place with an empty path, a container without brand and model: fewer lines, no empty bar, no "In" prefix (Tasks 2, 5 to 8).
3. A Kept label printed on 9 or 6 mm tape with **no web address configured** prints with the bare code; the same label on 12 mm tape answers `web_address_required` (Task 4).
4. A stored layout the new code does not know: an old line with `{"kind": "content_type", ...}`, a `kept_style` with an unknown style or orientation, an unknown medium width: the old layout prints as stored, the unknown value is refused with 422, an unknown width falls to the plain label (Tasks 1, 11).
5. Portrait asked on tape, on a landscape sheet cell, with the Kept style; Tower asked as landscape: the resolution of Spec 5.5, the variant name and the fallback reason reach the answer (Tasks 1, 8, 11, 14).

---

### Task 1: The style table and `resolve_variant` (pure)

**Files:**
- Create: `backend/app/integrations/kept/styles.py`, `backend/tests/unit/integrations/test_kept_styles.py`
- Modify: `backend/app/integrations/kept/codes.py` (docstring pointer to the Kept source only; `printed_code` unchanged, B3)

**Interfaces:**
- Produces: `class KeptStyle(StrEnum)`: `KEPT="kept"`, `NAME_FIRST="name_first"`, `HEADLINE="headline"`, `KIND_BAR="kind_bar"`, `TOWER="tower"`; `class KeptSize(StrEnum)`: `STANDARD`, `SMALL`, `LARGE`; `class KeptOrientation(StrEnum)`: `LANDSCAPE`, `PORTRAIT`; `@dataclass(frozen=True) class Medium`: `kind: Literal["ql","pt","cell"]`, `width_mm: int | None` (tape or roll width), `cell_w_hmm: int | None`, `cell_h_hmm: int | None`; `@dataclass(frozen=True) class Variant`: `id: str`, `style: KeptStyle`, `orientation: KeptOrientation`, `lines: int`, `qr: Literal["address","short_code","none"]`, `fallback_from: KeptStyle | None`, `note: str | None`; `def resolve_variant(style: KeptStyle, orientation: KeptOrientation, kind: Kind, medium: Medium, size: KeptSize = KeptSize.STANDARD) -> Variant`; `def shown_code(code: str) -> str` (3 + 3 around an ASCII hyphen; other lengths unchanged; the Kept source citation in its docstring).
- Consumes: `Kind` from `lines.py`.

- [ ] **Step 1: Write the failing tests.** `test_every_medium_resolves_for_every_style_orientation_and_kind` (grid: QL 62, QL 29, PT 24, 18, 12, 9, 6, 4 (3.5 mm), cells 70 x 36, 66.7 x 25.4, 45.7 x 25.4, 38.1 x 21.2, 25.4 x 10, 63.5 x 88.9 portrait; never raises), `test_the_rows_of_spec_5_2_are_pinned_by_id` (one assert per row: `kept_compact`, `kept_small`, `kept_large`, `headline`, `kind_bar`, `tower`, `kept_ql29`, `name_first_ql29`, `tower_ql29`, `kept_tape`, `name_first_tape`, `kept_tape_9_short`, `text_only_9`, `one_line_short_6`, `text_only_3_5`, cell ids), `test_a_style_without_a_variant_falls_back_in_the_fixed_order` (Tower on 9 mm tape gives `fallback_from == KeptStyle.TOWER`, id `kept_tape_9_short`; Kind bar on QL 29 gives `kept_ql29`; Name first on QL 62 gives `headline`), `test_qr_content_follows_the_tape_width` (`qr == "short_code"` on 9 and 6, `"address"` on 12 and up and on every QL and cell, `"none"` on 3.5 and on `text_only_9`), `test_tower_is_always_portrait_and_portrait_without_a_portrait_form_is_drawn_as_tower` (Spec 5.5 rows), `test_tape_and_landscape_cells_ignore_portrait`, `test_cell_thresholds` (three lines from 25 mm, two from 21, QR and code from 10; below 10 raises `VariantUnavailable`), `test_size_changes_only_the_ql62_kept_style`, `test_shown_code_groups_three_and_three_like_kept` (`shown_code("K7D2QX") == "K7D-2QX"`; `"AB"` unchanged), `test_no_variant_breaks_the_print_rules` (every variant's declared dots per module is at least 2, or 1 only where Spec 5.2 marks the print test, and its text size at least 2.5 mm).
- [ ] **Step 2: Run** `cd backend && pytest tests/unit/integrations/test_kept_styles.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `styles.py` with the table as module-level data (one tuple per matrix row, `id`, minimum medium, lines, qr, text mm, dots/module) and `resolve_variant` as a lookup with the fallback order requested, neighbour (`name_first` and `headline`), `kept`, `name_first`, plain; `VariantUnavailable(ValueError)` for a cell below 10 mm. The plain fallback returns `Variant(id="plain", ...)`.
- [ ] **Step 4: Run** the file. Expected: PASS. Counter-tests: remove the neighbour step: the Name-first-on-QL-62 test fails; return `address` on 9 mm: the QR-content test fails.
- [ ] **Step 5: Commit** `feat(kept): the style table and the automatic variant choice (1.9.0 P5b, #551)`.

---

### Task 2: The full place path and the lines (M5) and ADR 0091

**Files:**
- Modify: `backend/app/integrations/kept/lines.py` (`thing_lines`: line 2 is the joined path; `_SECOND_LINE_SOURCE["thing"]` becomes `place_path`; `in_place` is removed), `backend/app/integrations/kept/label.py` (`kept_lines` passes the steps), `docs/decisions/0091-a-kept-label-shows-the-full-place-path.md`, `docs/decisions/README.md`, `docs/decisions/register.md`
- Modify tests: `backend/tests/unit/integrations/test_kept_lines.py`, `test_kept_label.py`, `test_kept_label_builder.py`, `test_kept_plugin.py` (every `In <step>` expectation)
- Create: `backend/app/integrations/kept/path.py` with `def fit_path(steps: Sequence[str], measure: Callable[[str], int], max_width: int, *, last_steps: int | None = None) -> str`
- Test: `backend/tests/unit/integrations/test_kept_path.py`

**Interfaces:**
- Produces: `fit_path(...)` cuts at the **front** with `…` so the last steps stay (`UG › Büro › Regal 2 › Fach 3` becomes `… › Regal 2 › Fach 3`); `last_steps=2` keeps only the last two steps first (Spec 7, B4).

- [ ] **Step 1: Write the failing tests.** `test_a_thing_label_shows_the_full_path_without_the_location` (`["Home", "UG", "Büro"]` gives `UG › Büro`), `test_a_thing_outside_any_place_has_two_lines`, `test_the_in_prefix_is_gone`, `test_fit_path_cuts_at_the_front_and_keeps_the_last_steps`, `test_fit_path_last_two_steps`, `test_fit_path_never_returns_more_than_max_width` (with a fake measure), `test_a_single_step_longer_than_the_line_is_cut_inside_the_step`.
- [ ] **Step 2: Run** the three files. Expected: FAIL.
- [ ] **Step 3: Implement** `fit_path` and the `thing_lines` change; update the P4 tests to the new form (the old `In X` assertions are replaced, not deleted).
- [ ] **Step 4: Run.** PASS. Counter-test: restore the `In ` prefix: the first new test fails.
- [ ] **Step 5: ADR 0091 / D82** (owner side, the same commit): the full place path is the thing line, Kept's form, supersedes the P4 rule "In <last step>" (approved mockup p4-06 for things). Index and register rows.
- [ ] **Step 6: Commit** `feat(kept): a thing label shows the full place path (1.9.0 P5b, #551)`.

---

### Task 3: The `kept_label` content type, `KeptFacts` and the builder

**Files:**
- Modify: `backend/app/schemas/content_type.py` (`ContentType.KEPT_LABEL = "kept_label"`; `has_qr` true for it; `is_kept_label`), `backend/app/schemas/label_data.py` (`KeptFacts`, optional `kept` on `LabelData`, `LabelDefaults` gains `style: str`, `size: str`), `backend/app/schemas/print_request.py` (`RawLabelData.kept`), `backend/app/integrations/kept/label.py`, `backend/app/integrations/kept/plugin.py`
- Test: `backend/tests/unit/integrations/test_kept_label_facts.py`, `backend/tests/unit/schemas/test_kept_label_content_type.py`

**Interfaces:**
- Produces: `class KeptFacts(BaseModel)` frozen, `extra="forbid"`: `kind: Literal["container","place","thing"]`, `code: str` (6 characters, validated by `fold_short_code`), `name: str` (at most `LINE_MAX`), `place_path: tuple[str, ...]` (at most `PATH_MAX` steps), `brand_model: str | None`, `style: KeptStyle`, `orientation: KeptOrientation`, `size: KeptSize`; `def build_kept_facts(kind, *, name, brand, model, place_path, code, style, orientation, size) -> KeptFacts`; `build_kept_label(kind, lines, *, qr_payload)` stays for the generic types and legacy lines and gains `kept: KeptFacts | None = None` (B8).
- Consumes: `resolve_variant` types (Task 1), `place_path_of`, `container_lines` cleaning (Task 2's lines).

- [ ] **Step 1: Write the failing tests.** `test_facts_of_the_three_kinds_equal_the_lookup_and_the_webhook` (same item through `KeptPlugin.lookup` on the `fake_kept` helper and through `label_from_payload` give equal `KeptFacts`), `test_container_facts_clean_the_brand_and_model_like_p4`, `test_facts_refuse_a_bad_code_and_unknown_fields`, `test_a_name_is_bounded_and_stripped_of_control_characters`, `test_kept_label_needs_qr_payload_and_kept_facts`, `test_has_qr_for_kept_label`.
- [ ] **Step 2: Run.** FAIL.
- [ ] **Step 3: Implement.** The webhook and the lookup call `build_kept_facts`; the lookup and the webhook set `content_type="kept_label"` unless a decision or line names a generic content type (Task 11).
- [ ] **Step 4: Run** these files plus `test_kept_label.py`, `test_kept_plugin.py`. PASS. Counter-test: build the facts in the plugin and the webhook separately: the equality test fails.
- [ ] **Step 5: Commit** `feat(kept): the kept_label content type carries the item's facts (1.9.0 P5b, #551)`.

---

### Task 4: The QR content per medium and ADR 0090

**Files:**
- Modify: `backend/app/integrations/kept/label.py` (`qr_payload_for(variant, code, settings) -> str | None`), `backend/app/inbox/kept_execute.py` (the prepare-stage check), `backend/app/integrations/links.py` only if `stored_code_link` needs the bare form, `docs/decisions/0088-*.md` (header only), `docs/decisions/0090-the-qr-of-a-kept-label-follows-the-medium.md`, README and register
- Test: `backend/tests/unit/integrations/test_kept_qr_content.py`, `backend/tests/integration/test_kept_print_without_web_address.py`

**Interfaces:**
- Produces: `def qr_payload_for(variant: Variant, code: str, store: SettingsLike | None) -> str | None`: `"address"` gives `stored_code_link("kept", code, store)`, `"short_code"` gives the folded 6-character code, `"none"` gives `None`; `def needs_web_address(variant: Variant) -> bool` (true only for `qr == "address"`).
- Consumes: `Variant`, `fold_short_code`.

- [ ] **Step 1: Write the failing tests.** `test_the_bare_code_is_the_six_character_code_and_encodes_as_version_1` (decode from the rendered QR: version 1, alphanumeric mode, payload equals the code), `test_9_mm_tape_prints_without_a_web_address`, `test_12_mm_tape_without_a_web_address_answers_web_address_required` (the error code of ADR 0088, unchanged), `test_the_payload_label_url_is_never_used`, `test_a_bare_code_is_never_caller_text` (a hostile `short_code` is refused before the QR).
- [ ] **Step 2: Run.** FAIL.
- [ ] **Step 3: Implement.** The executor's prepare stage asks `needs_web_address(resolve_variant(...))` for roll and tape targets; page printers keep the deferred sheet check (ADR 0088 rule 2).
- [ ] **Step 4: Run.** PASS. Counter-test: make `needs_web_address` always true: the 9 mm test fails with `web_address_required`.
- [ ] **Step 5: ADR 0090 / D81** (owner side): **Supersedes 0088**, restated completely (rules 1 to 4 of 0088 adapted: the address rule for variants that carry the address, plus the bare code on 9 and 6 mm); only the header of 0088 changes (`Status: Superseded by 0090`, `Superseded by`); index and register rows of both; Related 0033, 0071, 0081.
- [ ] **Step 6: Commit** `feat(kept): the QR holds the bare short code on 9 and 6 mm tape (1.9.0 P5b, #551)`.

---

### Task 5: The renderer foundation and the Kept style on QL rolls

**Files:**
- Create: `backend/app/services/kept_label/__init__.py`, `draw.py` (shared: QR box with whole-dot modules, bold code, name wrap to N lines with `…`, front-cut path, width measuring), `ql.py` (QL variants), `backend/tests/unit/services/kept_label/__init__.py`, `test_ql.py`, `conftest.py` (the mockup's invented items: thing, container, place, and the worst-case names)
- Modify: `backend/app/services/layout_engine.py` (dispatch `ContentType.KEPT_LABEL` to `kept_label.render_kept_label(facts, qr_payload, medium)`), `backend/app/services/ql_layout.py` (orientation of each QL variant)

**Interfaces:**
- Produces: `def render_kept_label(facts: KeptFacts, qr_payload: str | None, medium: Medium) -> Image.Image` (resolves the variant itself with `resolve_variant`, returns the upright image of the variant as the backend expects it for its orientation, B8); `def kept_label_orientation(variant: Variant, tape_mm: int) -> LabelOrientation` (`ACROSS` for `kept_compact` and `kept_small`, `ALONG` for `kept_large` and every portrait variant).
- Consumes: `LayoutEngine._build_qr_image`, `spool_label.font` helpers, `ql_layout` QL 62 constants (696 dots, 300 dpi, 6 dots per module), Tasks 1 and 3.

- [ ] **Step 1: Write the failing tests** (`test_ql.py`): `test_kept_compact_is_62_wide_20_long_with_qr_at_6_dots_per_module` (image 696 px across, QR decodes to the address, modules are 6 px, quiet zone 2 modules along the feed), `test_kept_small_uses_4_dots_per_module_and_two_lines_without_the_path`, `test_kept_large_is_along_with_14_dots_per_module`, `test_kept_ql29_fits_306_dots_at_8_dots_per_module`, `test_the_code_leads_bold_and_is_grouped` (OCR-free: the draw call is recorded through a spy on `draw.text_line` with the string `K7D-2QX`), `test_worst_case_names_never_shrink_the_qr_and_end_in_an_ellipsis`, `test_one_very_long_word_is_cut_inside_the_word`, `test_nothing_is_inked_outside_the_printable_width`.
- [ ] **Step 2: Run** `pytest tests/unit/services/kept_label/test_ql.py -q`. FAIL.
- [ ] **Step 3: Implement** the foundation and the QL variants: geometry from the mockup page (box sizes in Spec 5.2); text sizes 2.7 mm em at least; `draw.py` holds nothing Kept-specific beyond the code line.
- [ ] **Step 4: Run.** PASS. Counter-test: size the QR box by the content: the worst-case test fails.
- [ ] **Step 5: Docs step:** add the variants and their status (Calculated, the Compact one Printed 2026-11-09) to a new table in `docs/learnings/print-feasibility.md` ("Kept labels"), rows with status per Spec 5.2.
- [ ] **Step 6: Commit** `feat(kept): the Kept style on QL rolls (1.9.0 P5b, #551)`.

---

### Task 6: The Kept style on P-touch tape

**Files:**
- Create: `backend/app/services/kept_label/tape.py`, `backend/tests/unit/services/kept_label/test_tape.py`
- Modify: `backend/app/services/kept_label/__init__.py` (dispatch), `backend/app/schemas/tape_geometry.py` only if a variant needs a geometry entry that `TAPE_GEOMETRY` lacks (the 6 mm and 3.5 mm one-line variants reuse `spool_label.narrow` helpers)

**Interfaces:**
- Produces: variants `kept_tape` (24 and 18 mm, 3 lines, 4 and 3 dots/module), `kept_tape_12` (two or three lines), `kept_tape_9_short`, `text_only_9`, `one_line_short_6`, `text_only_3_5`.
- Consumes: Tasks 1, 4, 5; the narrow-tape helpers `spool_label.narrow` (QR as the general layouts draw it, text from the front on 3.5 mm).

- [ ] **Step 1: Write the failing tests:** per width the image height equals `TAPE_GEOMETRY[w].printable_px`; `test_9_mm_qr_decodes_to_the_bare_code_at_2_dots_per_module`; `test_6_mm_qr_is_version_1_at_1_dot_per_module_and_decodes`; `test_3_5_mm_has_no_qr_and_the_text_starts_at_the_front`; `test_12_mm_with_and_without_a_path_has_three_or_two_lines`; `test_18_and_24_mm_use_the_modules_of_spec_5_2`; `test_text_is_at_least_2_5_mm_em_on_every_tape`; `test_a_long_name_never_overflows_the_strip_height`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: draw the full address on 9 mm: the decode test fails with a different payload.
- [ ] **Step 5: Docs step:** rows for tape in the print-feasibility table: 9 mm and 6 mm short code **Decided**, 24/18 **Calculated**; "Open checks" lines for the 6 mm one-dot QR and the 9 mm bare code.
- [ ] **Step 6: Commit** `feat(kept): the Kept style on P-touch tape (1.9.0 P5b, #551)`.

---

### Task 7: Name first and Headline

**Files:**
- Create: `backend/app/services/kept_label/name_first.py`, `backend/tests/unit/services/kept_label/test_name_first.py`
- Modify: `backend/app/services/kept_label/__init__.py`

**Interfaces:**
- Produces: variants `headline` (QL 62 across, 62 x 30 to 38, name 7 mm on one or two lines, QR row below with code and path), `name_first_ql29` (90 x 29, name 6.2 mm left, QR right, path and code bottom), `name_first_tape` (24, 18, 12 mm; name 5.4 mm on up to two lines on 24 mm).

- [ ] **Step 1: Write the failing tests:** `test_headline_length_follows_the_content` (a one-line name gives a shorter label, a place 30.32 mm, a thing 37.88 mm), `test_headline_name_is_the_tallest_text`, `test_name_first_ql29_is_306_dots_across_and_decodes`, `test_name_first_on_tape_fits_each_width`, `test_path_is_dropped_where_there_is_no_third_line`, `test_worst_case_names`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** (reuses `draw.py`). **Step 4: Run.** PASS. Counter-test: let the name grow the QR row: the worst-case test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (all Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Name first and Headline styles (1.9.0 P5b, #551)`.

---

### Task 8: Kind bar and Tower, and the orientation rules

**Files:**
- Create: `backend/app/services/kept_label/kind_bar.py`, `tower.py`, `symbols.py` (hexagon, pin, box as vector paths drawn by `ImageDraw`), tests `test_kind_bar.py`, `test_tower.py`, `test_orientation.py`
- Modify: `backend/app/services/kept_label/__init__.py`, `backend/app/services/ql_layout.py` (portrait variants are `ALONG`)

**Interfaces:**
- Produces: variants `kind_bar` (QL 62 across, 62 x 28, black bar with the symbol and the code in white, 6 dots/module), `tower` (QL 62, 62 x 64 portrait, 12 dots/module), `tower_ql29` (29 x 44 portrait, 8 dots/module, last two steps of the path on one line); `symbol_for(kind) -> Callable[[ImageDraw.ImageDraw, tuple[int, int, int, int]], None]`.

- [ ] **Step 1: Write the failing tests:** `test_the_three_kinds_have_three_different_symbols`, `test_the_kind_bar_is_a_solid_band_of_the_declared_height_and_the_code_is_white`, `test_tower_qr_is_centred_on_top_and_decodes`, `test_tower_on_ql29_keeps_the_last_two_steps_of_the_path`, `test_portrait_requests_follow_spec_5_5` (the table row by row through `render_kept_label`: Kept style portrait on QL 62 renders as the tower and the returned variant says `fallback_from == KeptStyle.KEPT`), `test_a_portrait_label_is_printed_along_not_rotated_by_the_renderer`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run.** PASS. Counter-test: ignore orientation: the portrait test fails.
- [ ] **Step 5: Docs step:** rows in the print-feasibility table (solid bar: print test; tower: Calculated).
- [ ] **Step 6: Commit** `feat(kept): the Kind bar and Tower styles and the orientation rules (1.9.0 P5b, #551)`.

---

### Task 9: Sheet cells

**Files:**
- Modify: `backend/app/sheets/cell_render.py` (`map_content_type` keeps `KEPT_LABEL` and draws it without QR when `allow_qr` is false; a cell renderer for `KEPT_LABEL`), `backend/app/sheets/print_service.py` (`_drawn_content_type`, `allow_qr_for` accept `KEPT_LABEL`), `backend/app/services/kept_label/cell.py`
- Test: `backend/tests/unit/sheets/test_kept_cell.py`, `backend/tests/unit/services/kept_label/test_cell.py`

**Interfaces:**
- Produces: `def render_kept_cell(facts: KeptFacts, qr_payload: str | None, cell_w_hmm: int, cell_h_hmm: int, *, allow_qr: bool) -> Image.Image`; variants `kept_cell_3`, `kept_cell_2`, `qr_and_code`, `headline_cell`, `kind_bar_cell`, `tower_cell`.

- [ ] **Step 1: Write the failing tests:** the cells of the mockup (A4 24-up 70 x 36 in the Kept style, Headline and Kind bar; Letter 30-up 66.7 x 25.4; A4 40-up 45.7 x 25.4; A4 65-up 38.1 x 21.2 two lines; 189-up 25.4 x 10 QR and code; portrait 63.5 x 88.9 tower), one decode assertion each; `test_a_cell_without_qr_draws_text_only_and_needs_no_web_address`; `test_a_cell_below_10_mm_is_refused_by_check_item_fits`; `test_the_variant_follows_the_cell_not_a_name` (a custom cell of 50 x 30 gets `kept_cell_3`).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the existing sheet tests (unchanged). PASS. Counter-test: choose by sheet name: the custom-cell test fails.
- [ ] **Step 5: Docs step:** sheet rows in the feasibility table.
- [ ] **Step 6: Commit** `feat(kept): Kept labels on sheet cells (1.9.0 P5b, #551)`.

---

### Task 10: Settings keys, the migration and ADR 0089

**Files:**
- Modify: `backend/app/settings_store/registry.py` (new `style` and `size` per kind; `content_type`, `layout_preset`, `orientation` removed; `KEPT_LABEL_PRESETS` and `KEPT_LABEL_ORIENTATIONS` removed), `backend/app/integrations/kept/label.py` (`label_defaults_for` reads style and size)
- Create: `backend/alembic/versions/2026_12_16_0001-<rev>_kept_label_style.py` (revision after the head at implementation time), `backend/tests/unit/test_kept_label_style_migration.py`, `docs/decisions/0089-a-kept-labels-style-is-set-per-kind-and-the-variant-follows-the-medium.md`, README and register

**Interfaces:**
- Produces: setting keys `integrations.kept.label.<kind>.style` (enum of `KeptStyle`, default `kept`) and `.size` (enum of `KeptSize`, default `standard`); `def kept_style_of(store: SettingsLike | None, kind: Kind) -> tuple[KeptStyle, KeptSize]`.
- This task builds the **proposal** of Spec 9.1 and 9.2 (open question Q3a). If the maintainer answers differently before the task starts, adjust this task and its migration table first.

- [ ] **Step 1: Write the failing tests.** Migration (the frozen copy imports nothing from `app`): `test_a_stored_content_type_becomes_style_kept`, `test_orientation_along_becomes_size_large`, `test_small_qr_becomes_size_small`, `test_compact_and_standard_become_size_standard`, `test_a_kind_without_stored_rows_gets_no_row`, `test_old_rows_are_deleted`, `test_downgrade_writes_preset_and_orientation_back`, `test_the_migration_equals_the_table_in_the_spec` (the table as data in the test); settings: `test_defaults_are_kept_and_standard`, `test_an_unknown_style_is_refused_422`, `test_the_old_keys_are_gone_from_the_registry`.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** the changed files plus `test_settings_registry*`. PASS. Counter-test: skip the `along` rule in the migration: the `large` test fails.
- [ ] **Step 5: ADR 0089 / D80** (owner side): style per kind, variant per medium by a pure function with a fixed fallback, the per-kind preset, content type and orientation settings replaced; Related 0071, 0081, 0087. Index and register.
- [ ] **Step 6: Docs step:** the Kept settings page text in `website/src/content/docs/integrations/kept.md` (en and de) and `docs/site` if it names the old fields.
- [ ] **Step 7: Commit** `feat(kept): the label format per kind is a style and the medium picks the variant (1.9.0 P5b, #551)`.

---

### Task 11: Server wiring, the `kept_style` layout kind and the inbox API

**Files:**
- Modify: `backend/app/inbox/layouts.py` (register `kept_style`: value schema `{style, orientation?}`; unknown values `422 invalid_request`), `backend/app/inbox/sources.py` (the Kept source offers the five styles for the select; the generic content types stay for rules, Spec 9.4), `backend/app/integrations/kept/label.py` (`decision_content_type` returns `kept_label` for a Kept decision without a layout or with a `kept_style`), `backend/app/inbox/kept_execute.py`, `backend/app/inbox/rule_tester.py`, `backend/app/inbox/sources.py::_kept_preview`, `backend/app/api/routes/inbox_*.py` (the layouts offered per source; the resolved variant name and `fallback_from` in the check and preview answers), `backend/app/api/routes/lookup*.py` (label defaults with `style` and `size`)
- Test: `backend/tests/unit/inbox/test_kept_style_layout.py`, `backend/tests/integration/test_kept_style_end_to_end.py`

**Interfaces:**
- Produces: layout `{"kind": "kept_style", "style": <KeptStyle>, "orientation": <KeptOrientation>}`; `GET` of the offered layouts for a Kept line returns the five styles (not the six generic ones); the check and preview answers carry `variant: {id, style, fallback_from, note}`.
- Consumes: Tasks 1, 3, 4, 10.

- [ ] **Step 1: Write the failing tests:** `test_the_select_of_a_kept_line_offers_the_five_styles_and_no_generic_layout`, `test_another_source_still_offers_its_generic_layouts`, `test_a_line_with_a_stored_generic_layout_still_prints_as_stored`, `test_kept_style_unknown_value_is_422`, `test_lookup_webhook_tester_and_cart_print_the_same_label_for_the_same_item` (one fixture, four entry points, equal rendered bytes), `test_a_decision_without_a_layout_uses_the_kinds_style`, `test_orientation_defaults_to_landscape`, `test_the_preview_names_the_variant_and_the_fallback`, `test_a_rule_that_names_a_generic_content_type_prints_it_as_in_p5a` (unchanged P5a behaviour).
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement.** **Step 4: Run** plus the P5a Kept tests unchanged (`test_kept_*`, the webhook integration tests). PASS. Counter-test: build the label per entry point separately: the equal-bytes test fails.
- [ ] **Step 5: Regenerate** `frontend/src/api/schema.gen.ts` and `website/openapi/labelyard.json`; commit with the task.
- [ ] **Step 6: Commit** `feat(kept): the inbox offers Kept styles and orientation, one builder everywhere (1.9.0 P5b, #551)`.

---

### Task 12: Mockups P5b-2 to P5b-5 for approval (no product code)

**Files:**
- Create: `docs/designs/1.9.0/p5b-02-kept-settings-style.html`, `p5b-03-kept-print-dialog.html`, `p5b-04-kept-inbox-select.html`, `p5b-05-kept-rule-editor.html`, PNGs under `docs/designs/1.9.0/png/`
- Modify: `docs/designs/1.9.0/src/pages/` (one module per page, as `p5b-01.mjs`), `docs/designs/1.9.0/README.md`

- [ ] **Step 1:** Load the design skills. Build the four pages in the style of the P5a mockups, 1280 and 390 px, 390 x 500 with the keyboard, light and dark: P5b-2 settings (five style cards per kind, the variant preview for the selected printer's medium, QL 62 size select, copies); P5b-3 print dialog (style, resolved variant, fallback note, the `short_code_qr` note on 9 and 6 mm); P5b-4 inbox select (five styles, the landscape/portrait control in each state of Spec 5.5: Tower fixed, tape disabled, cell shape note, the "Previous layout" entry); P5b-5 rule editor (style option next to the picker; both shapes of Q3b).
- [ ] **Step 2:** Rebuild and shoot (`node ../docs/designs/1.9.0/src/build.mjs`, `shoot.mjs`, `quantize.py`), `sh docs/designs/1.9.0/src/leakcheck.sh`.
- [ ] **Step 3:** Commit `docs(design): Kept style settings, dialog, inbox select, rule editor mockups (1.9.0 P5b, #551)`; ask the maintainer for approval; tasks 13 to 15 wait for it.

---

### Task 13: Settings UI (style per kind)

**Files:**
- Modify/Create under `frontend/src/features/settings/integrations/` (the Kept label format block), `frontend/src/features/lookup/keptDefaults.ts`, `LayoutChoice.tsx` for Kept items; tests `*.test.tsx`; Lingui catalogs
- Test: `frontend/src/features/settings/integrations/KeptLabelStyle.test.tsx`, `frontend/e2e/kept-label-style.spec.ts`

**Interfaces:** Consumes the settings keys and `label_defaults` of Tasks 10 and 11 from `schema.gen.ts`; no rule in the client (the variant name comes from the server).

- [ ] **Step 1: Write the failing tests:** the five cards per kind render in the fixed order; choosing one saves `style`; the size select shows only when the active printer's medium offers a size; the preview image comes from the preview route; a failed save shows an error and no stale selection; with the keyboard open on 390 x 500 the field and the primary button stay in view.
- [ ] **Step 2: Run** `pnpm -C frontend test KeptLabelStyle`. FAIL. **Step 3: Implement** to the approved P5b-2. **Step 4: Run** plus `pnpm -C frontend lint typecheck`. PASS. Counter-test: render the old three fields: the test for their absence fails.
- [ ] **Step 5: Commit** `feat(ui): the Kept label format per kind is a style (1.9.0 P5b, #551)`.

---

### Task 14: Inbox select and print dialog (styles and orientation)

**Files:**
- Modify: `frontend/src/features/inbox/` (the layout select of a Kept line: five styles, the orientation control, the read-only "Previous layout" entry), `frontend/src/features/lookup/ItemView.tsx`, `LabelSources.tsx` (sources without `in_place`), `ItemPreview.tsx`
- Test: `frontend/src/features/inbox/KeptLayoutSelect.test.tsx`, `CartLayout.test.tsx` (extended), `frontend/e2e/kept-inbox-select.spec.ts`

- [ ] **Step 1: Write the failing tests:** a Kept line lists the five styles and no generic layout; another source's line lists its own; choosing Tower fixes portrait and disables landscape with the reason; on a tape printer the control is disabled with "Tape prints as a strip"; on a landscape sheet the note names the cell shape; an old line shows "Previous layout" and keeps it until a style is chosen; the saved layout is `{"kind": "kept_style", ...}`; the preview shows the variant name and the fallback note from the server.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-3 and P5b-4. **Step 4: Run** the changed tests plus Playwright for the new spec. PASS. Counter-test: offer landscape for Tower: the control test fails.
- [ ] **Step 5: Commit** `feat(ui): a Kept line chooses a style and landscape or portrait (1.9.0 P5b, #551)`.

---

### Task 15: Rule editor and tester

**Files:**
- Modify: `frontend/src/features/settings/rules/` (the Kept decision's layout field per the answer to Q3b; the tester shows the resolved variant), tests `RuleTester.kept.test.tsx`, `RuleEditor.kept.test.tsx`
- This task builds the shape the maintainer chose for Q3b; **default if unanswered: the styles are offered next to the generic content types** (Spec 9.4).

- [ ] **Step 1: Write the failing tests:** a Kept decision can name a style (and orientation); the tester shows the winning decision's variant and fallback note; a rule that still names a generic content type is shown and editable; no change for other sources.
- [ ] **Step 2: Run.** FAIL. **Step 3: Implement** to P5b-5. **Step 4: Run.** PASS. Counter-test: drop the variant line: the tester test fails.
- [ ] **Step 5: Commit** `feat(ui): Kept rule decisions can name a style (1.9.0 P5b, #551)`.

---

### Task 16: Docs, hardware check and the end of the package

**Files:**
- Modify: `website/src/content/docs/integrations/kept.md` and `de/integrations/kept.md` (styles, the automatic variant, orientation, the bare code on narrow tape and what it means for a phone camera, the full place path), `backend/app/integrations/kept/README.md`, `README.md` (one line), `docs/learnings/print-feasibility.md` (after the maintainer's report), `docs/site` pages naming the old settings
- Test: `pnpm -C website build`, `pnpm -C website check:openapi`, `sh docs/designs/1.9.0/src/leakcheck.sh`

- [ ] **Step 1: Docs (en, de)** from Spec 5 to 9; the matrix as a table; what an update changes (the label looks different; stored values migrated; old lines keep their layout).
- [ ] **Step 2: Hardware.** Ask the maintainer to print on one QL (Kept style compact, small, large, Kind bar, Tower), one P-touch (24 or 12 mm, and 9 and 6 mm with the bare code: does Kept's scanner read it), one label sheet (24-up, 65-up and the 189-up QR and code). Record each result (invented names, size, result) in `docs/learnings/print-feasibility.md` and move "Calculated" rows to "Printed" or mark them not recommended; fix the table in the same commit if a print refutes it. The builder never fakes a print.
- [ ] **Step 3:** `pnpm -C website build`, the leak check; commit `docs(kept): label styles per medium (1.9.0 P5b, #551)`.

---

### Task 17: ADR reconciliation and ship gate

**Files:**
- Modify: whatever the reviews find; this plan's checkboxes; `docs/decisions/` rows if an ADR is missing

- [ ] **Step 1: ADR reconciliation** (milestone rule): table Decision, Source, Record, Status for M1 to M7 and B1 to B9 of the spec; 0089, 0090 and 0091 `Accepted`; 0088 shows `Superseded by 0090`; no merged ADR edited in its text; the table goes into the PR description.
- [ ] **Step 2: Whole-branch review** on the most capable model with the repository and the four lenses (`code-review-lenses.md`): Taint (Kept text and the code reaching a QR or a log), Outcome (render each variant of the matrix, decode, compare with the spec), unchanged dependencies (`LayoutEngine` dispatch, the sheet pipeline, `accept_deferred_job`, the P5a webhook), Runtime/temporal (the migration order with P5a data, a QR built before the web address is set). Run the self-sweep of "later" promises (`grep` the repo for `noch nicht`, `not yet`, `P5b`, `In <`) and fix every stale statement.
- [ ] **Step 3:** open the PR into `milestone/1.9.0` (`feat(kept): Kept label layouts per medium (1.9.0 P5b, #551)`, `Closes #551`, the Decision section); wait for CI with `wait-pr.sh --request-codex`; fix every Codex and Copilot finding (Minor too); re-request after each fix.
- [ ] **Step 4:** after any rebase re-run Tasks 1 to 11 tests. Merge only on green CI, resolved findings and the maintainer's go. Tick every box of #551; close it only at 0 open boxes.

---

## Self-review notes (not tasks)

- **Spec coverage:** M1 and the matrix (1, 5 to 9); M2 and Spec 6 (1); M3 and Spec 8 (4); M4 and 9.1 and 9.2 (10, proposal); M5 and Spec 7 (2); M6 and 9.4 (11, 14); M7 and 5.5 (1, 8, 11, 14); 9.3 API (3, 10, 11); 10 security (Review Focus 1, Task 17); 11 tests (every task); 12 mockups (12); 14 ADRs (2, 4, 10, 17).
- **Dependencies:** 1 gates 3 to 11; 3 gates 5 to 9; 4 needs 1 and 3; 10 and 11 need 3 and 4; 13 to 15 need 12 approved; 16 and 17 last.
- **Open questions that change a task:** Q1 (enum and matrix, Task 1), Q2 (`shown_code`, Task 1), Q3a (Task 10), Q3b (Task 15), Q3c (Tasks 1, 8, 14).
- **Counter-tests** name the layer that fires (distinct test or error code), per the package convention.
