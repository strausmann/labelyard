<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 1.9.0 P3: the print inbox and the rule set

- **Date:** 2026-12-13
- **Status:** design for maintainer review; mockups (section 17) gate the UI tasks, ADRs (section 18) gate the merges
- **Milestone:** [1.9.0](https://github.com/strausmann/labelyard/milestone/9), package **P3**, issue #27 ("Print inbox and the rule set")
- **Replaces:** `docs/superpowers/specs/2026-11-09-print-inbox-design.md` and its plan (branch `docs/print-inbox-design`, written against 1.4/1.5). This file is self-contained; the old branch is not merged and can be deleted once this design is approved.
- **Builds on:** [`2026-12-09-milestone-1.9.0-design.md`](2026-12-09-milestone-1.9.0-design.md) (D1, D2, D6, D8, D9, D18, D21, D22, D23, D25), [`2026-12-12-p2-integration-settings-design.md`](2026-12-12-p2-integration-settings-design.md) (settings pages per integration), ADR 0046 (cart and batch), ADR 0053/0054 (sheet archive), ADR 0059 (Grocy label webhook token), ADR 0049 (settings), ADR 0034 (migrations and the way back), ADR 0043 (event stream), ADR 0047 (one process).
- **Decision marking:** **"M#"** is a maintainer decision of the old design's section 4 (numbers 1 to 17, taken from #27 and the maintainer's answers of 2026-11-09); **"D#"** is a decision of the 1.9.0 milestone design. **(builder's call)** marks what neither covers; all of them are collected in section 19.

## 1. Intent

The cart is a per-browser list in `localStorage` (`frontend/src/features/lookup/cart.ts`). What is collected on the phone cannot be printed from the desktop, and no other app can put anything into it. Integrations that deliver labels either print at once (Grocy's label webhook) or cannot deliver at all.

P3 builds two things that belong together:

1. **The print inbox**: a server-side list of labels waiting to be printed, shared by every device and fillable by other apps. It replaces the local cart. Sheets are filled at the laser from it: load a sheet, scan its QR code, print what was collected onto exactly that sheet.
2. **The rule set** (D1, D21, D22): one central, ordered set of rules that decides, for every incoming label, whether it prints now, goes to the inbox, or is not printed, and with which printer and layout. Grocy's label webhook is the first integration routed through it; later integrations only plug in.

## 2. Scope: what P3 builds and what later packages plug in

| P3 builds | Later packages only plug in |
|---|---|
| Inbox table, API, events, limits, expiry, idempotency, scope `inbox`, freshness, refresh and diff, tape and sheet print from the inbox | **P4**: Kept and Paperless plugins (`lookup`), details, search. Inbox lines from Kept use the Kept plugin as their lookup source |
| Storage of **image lines** (table, limits, expiry, display) | **P5 (#410)**: the image *print path*, rasterising PDF, the compatible endpoint that adds image lines; `GET /printers` native sizes |
| Rule engine, its tables, API, rule editor, rule tester, per-integration default tab | **P5**: the rule sources of Kept (webhook), Snipe-IT (poll), Spoolman (event stream), Fridge Assistant (endpoint); cut per job (#477); UI proposals from rules for single/list/bulk print (D22, #383) |
| Grocy's label webhook routed through the rule set; migration of today's Grocy label settings into a default plus rules | **P6**: the layout catalogue; its layouts are a new `LayoutRef` kind |
| Webhook call log (M17) for the routes that exist | Later receivers write to the same log |
| Server cart UI, selection, sheet preview from the selection, scan to sheet, migration from `localStorage` | |

**Extension points P5 and P6 use** (all are code registries, so no later package edits P3 files other than adding an entry):

- `app/inbox/sources.py`: `RULE_SOURCES: dict[str, RuleSource]`. A `RuleSource` declares the integration's display name, its **properties** (name, type, enum choices, label), `extract_properties(raw_payload) -> dict`, the layouts it offers (`content_type` list), and optional preset rules. P3 registers `grocy`. P5 registers `kept`, `snipeit`, `spoolman`, `fridge_assistant`.
- `app/inbox/service.py`: `add_label_line(...)` and `add_image_line(...)`, the only writers of lines. P5's endpoints call them; they do not touch the tables.
- `app/inbox/rules.py`: `evaluate(integration, properties) -> Outcome`, `resolve(outcome) -> list[ResolvedDecision]`, and `execute(decisions, line_factory, printer_ports)` (park or print now). A receiver extracts properties, calls `evaluate` and `execute`, and records the call (`webhook_calls.record`).
- `LAYOUT_KINDS: dict[str, LayoutKind]` (section 7.1): P3 registers `content_type`; P6 registers `catalogue`.
- `IMAGE_PRINTERS: dict[str, ImagePrinter]` (section 6.1): empty in P3; P5 registers `tape`, `roll`, `sheet`.
- `CUT_VALUES` (section 7.1): P3 accepts `printer_default` only; P5 enables `half` and `full`.
- `webhook_calls.record(...)` (section 9.3).

## 3. Goals, non-goals, anti-goals

**Goals** (M-numbers in brackets)

1. A label added on the phone appears on the desktop's cart page without a reload, and the other way round. [M1]
2. A Grocy label webhook is routed by the rule set; installations that work today keep working unchanged. [D1, M2]
3. At the laser: load a sheet, scan its QR code, see the selected inbox lines placed on that sheet, print; only what was printed leaves the inbox. [M3]
4. The user chooses per device which lines go onto a print. [M4]
5. The user decides whether parked lines print the data captured when they were added, current data, or current data with the captured data as fallback. [M6]
6. The user can review before printing what changed at the source and accept or keep each change. [M7]
7. A retried webhook never adds a line twice. [M8]
8. A key handed to another app can add to the inbox and do nothing else. [M8]
9. The user can see, test and reorder the rules without reading code; a rule tester shows which rule a given payload would hit and what it would do, without printing. [D21, D22]
10. Every call to a hub webhook is recorded and viewable. [M17]

**Non-goals**

- Named or multiple carts, per-user inboxes (the hub has no user records; section 13.4).
- A per-integration override of the freshness setting.
- Printing image lines (P5).
- Cut per job and mixed-cut runs (P5, D6).
- The Kept, Snipe-IT, Spoolman and Fridge Assistant receivers (P5), the Kept and Paperless plugins (P4), the layout catalogue (P6).
- Free-text search (#242), item details (#244).
- A daily e-mail or JMAP report. It will consume the "expires in N days" data of section 11.
- Changes to Grocy itself.

**Anti-goals**

- A line added to the inbox printing by itself. Parking means waiting for a person.
- A refresh changing a stored snapshot without the user accepting it.
- An enqueue-only key reading the inbox, printing or deleting anything.
- A selection on one device changing what another device prints.
- Upstream text reaching the UI as markup or a link target, or a secret or request body appearing in an error message or the call log.
- An update to 1.9.0 changing what an existing installation prints (milestone anti-goal).

## 4. What exists today (milestone branch `milestone/1.9.0`, after P2)

| Area | State | Where |
|---|---|---|
| Cart | Browser-local only. `localStorage` key `lph.cart`; a line is `{app, id, name, content_type, copies}`; same `(app, id)` merges copies; copies 1 to 10; apps `snipeit`, `grocy`, `spoolman`; cross-tab sync through the `storage` event | `frontend/src/features/lookup/cart.ts:28-29, 52, 68, 99-101, 110` |
| Cart print (tape) | The **whole** cart goes as one batch, no selection; each line is a `lookup`, so the hub looks the item up again at print time (always "fresh", no fallback); lines leave the cart after `202`, by what was sent | `cart.ts:124 (removeItems)`, `CartPage.tsx:122-132`, ADR 0046 items 10, 11 |
| Cart print (sheet) | For an IPP printer `SheetSection` takes the whole cart, renders a debounced server preview (`PREVIEW_DEBOUNCE_MS = 400`) and prints; a partial print takes out only the queued copies in the browser | `frontend/src/features/sheets/print/SheetSection.tsx:82, 228, 344`, `CartPage.tsx:266` |
| Cart page, read-only | `readOnly = useSession().scope === "read"`; the print button is disabled with a hint | `CartPage.tsx:93, 249, 259` |
| Cart icon | Permanent top-bar icon, badge counts entries (rows), "99+" above 99 | `frontend/src/shell/CartButton.tsx:11-24`, ADR 0046 item 9 |
| Sheet scan | A scanned sheet QR resolves to the sheet page `/sheet/{code}`; the sheet page links to `/cart?sheet=<code>` | `frontend/src/features/sheets/resolver.ts:55`, `SheetDetail.tsx:326`, `CartPage.tsx:102`, `router.tsx:168` |
| Sheet routes | `POST /api/v1/print/{printer_key}/sheet/preview` (`read`, writes nothing) and `POST /api/v1/print/{printer_key}/sheet` (`print`); items are `SheetItem` (raw `data` **or** `lookup`, `purpose`, `source`, `ref`); at most 500 items, 50 placements; `409 insufficient_cells` carries `free_cells`, `needed`, `shortfall`; `PreviewCell.item_index` maps a new cell to a request item | `backend/app/api/routes/sheet_print.py:108, 204`, `schemas/sheet_print.py:54, 85, 180`, `sheets/errors.py:340-350` |
| Batch route | `POST /api/v1/print/{printer}/batch`, at most 500 items, `half_cut_override`; split into tape sub-jobs of 50 labels | `schemas/print_batch.py:20`, `services/batch_dispatch.py:26`, `services/print_queue.py:98` |
| Raw label data | `RawLabelData` (title, primary_id, qr_payload, secondary ≤ 10, items ≤ 100, swatch), every text ≤ 512 | `schemas/print_request.py:78-97` |
| **Grocy label webhook (built, #281)** | `POST /api/v1/webhook/grocy/label`, **JSON only**, body ≤ 1 MiB, answers within 1.5 s with `202 {job_id}`. Auth: a `print`-scope key as URL `token` or `X-Label-Hub-Key` (ADR 0059; `read` refused 403, `admin` refused 403 `token_scope_too_wide`). Label type comes from the Grocycode (`product`, `stock_entry`, `chore`, `battery`, `recipe`). Target: per type printer, else default printer, else first enabled tape printer. Tape: `accept_deferred_job`; page printer: `GrocySheetLabels.accept` puts the label into the lowest free cell of the fullest started sheet of the configured sheet type, else a new sheet. Content errors answer `202` with a `failed` job. Payload fields read: `grocycode`, `product`/`chore`/`battery`/`recipe`, `due_date` (a localised string, printed as line 3 of a stock entry). No Grocy API call, no stock-entry parsing, no form encoding | `backend/app/api/routes/grocy_label.py:134, 160-167, 267-367`, `schemas/grocy_label.py:28-154`, `sheets/grocy_sheet.py`, `api/dependencies/token_auth.py` |
| Grocy label settings | Flat settings: `integrations.grocy.label.enabled`, default `…label.printer` and `…label.sheet_type`, and per type `…label.<type>.{content_type,printer,sheet_type}`; defaults `qr_two_lines`, `qr_three_lines` for stock entries; a target is a unit (a type with its own printer uses its own sheet type) | `settings_store/registry.py:46-96` |
| Token hygiene | `uvicorn.access`/`error` filter hides `token=` and key shapes; the hub writes its own redacted access line | `observability/redact_query.py:52`, ADR 0059 items 6 to 9 |
| Legacy webhooks | `POST /api/v1/webhook/spoolman` and `/grocy` (JSON `{product_id,type,quantity}`), shared secret `X-API-Key` = `access.webhook_api_key`; look the item up and print now on the first enabled tape printer through `submit_print_job`. **#188 is fixed**: these jobs reach the queue | `api/routes/webhooks.py:91, 123-157, 161, 199`, `settings_store/registry.py:216` |
| Scopes | Linear `read` ⊂ `print` ⊂ `admin`; the effective scope is the highest of the three in the key's `scopes` list; a key with none is refused `401 key_no_scopes`; `AuthContext.scope` is one literal. The key form offers three scopes | `auth/dependencies.py:66-81, 332-345`, `models/api_key.py:26`, `AccessKeys.tsx:21` |
| Browser sign-in | A `read` key cannot sign in (`403 scope_too_low`); read-only sessions come from SSO or the Basic bypass downgrade | `api/routes/auth_session.py:172-180` |
| Tenancy | No user model. Credentials are API keys, sessions minted from them, SSO header, Basic bypass. Everything a credential may see is hub-wide, limited only by `allowed_printer_ids` | `auth/dependencies.py`, ADR 0053 |
| Settings | Flat key/value store, kinds `str/int/float/bool/url/secret/enum`, env locks, sealed secrets (ADR 0049) | `settings_store/registry.py`, `store.py` |
| Integration contract | `IntegrationPlugin.lookup(identifier) -> LabelData`; optional `SearchablePlugin`; plugins: `grocy`, `snipeit`, `spoolman` (no Kept, no Paperless plugin yet); lookups that fan out share `MAX_BATCH_LOOKUPS = 8` and one deadline | `integrations/base.py:28-70`, `services/lookup_gate.py:24` |
| Events | SSE `GET /api/v1/events`: channels `hub`, `sheets`, `printer:{id}:…`; the browser maps event types to query invalidation | `api/routes/events_v1.py:79, 503`, `frontend/src/api/events.ts:31, 119` |
| Notifications | The notification centre **derives** its entries in the browser from jobs, printers, sheets and `GET /api/v1/notices` (hub-kept one-time notes in `internal.notices`, kinds `sheet_type_verified`, `sheet_type_updated`, `catalog_migration_failed`); an entry id that changes is a new entry | `frontend/src/features/notifications/derive.ts`, `api/routes/notices.py`, `schemas/notices.py:30`, `seed/sheet_seed.py:89` |
| Settings UI | P2: `/settings/integrations/{app}/{tab}` with a tab registry; Grocy has tabs `connection`, `labels` (`GrocyLabelSettings`, per-type table and the Grocy config block); tab addresses are a stable contract (D60) | `features/settings/integrations/tabs.ts:26`, `router.tsx:253-255`, `GrocyLabelSettings.tsx` |
| Jobs | No column for where label data came from; `payload` and `result` are JSON | `models/job.py:94-127` |
| DB writes | `write_transaction(session)` takes SQLite's write lock before the first read; the hub is one process | `repositories/write_lock.py:83`, ADR 0047 |
| Request bodies | Global limit 2 MiB | `api/body_limit.py:33` |
| Cleanup | A periodic task for jobs and sessions | `services/cleanup_task.py:26` |

**Not built** (all of P3): inbox, idempotency, image storage, scope `inbox`, `inbox` event channel, refresh and diff, freshness setting, the rule set, the webhook call log, the Kept receiver and plugin.

**Surprises that shaped this design** (details in the sections named):

- The old design's Grocy receiver (form encoding, `details`, stock-entry parsing, background enrichment, `?mode=`/`?printer=`) was **not** what got built. The built route is simpler and bound by ADR 0059. This design routes the built route (section 9.1) and drops the old section 8.1.
- A **page printer already receives Grocy labels directly** (fullest started sheet, else a new sheet). The old decision "page printers always park" would change what an installation prints today. D1 replaces it.
- The notification centre has no server list; notifications are derived in the browser (section 11).
- The `inbox` scope does not exist yet; it is one new level at the bottom of the scope chain (section 13.1).

## 5. Maintainer decisions

### 5.1 Of the old design: kept, superseded

Wording is the old section 4's, shortened only where noted. "Kept" means binding as written.

| M# | Decision | Status in this design |
|---|---|---|
| M1 | **Server-side cart = print inbox**, replacing the localStorage cart, so phone and desktop share it and other apps can add to it. Existing local carts migrate to the server once on first load, then local storage is cleared | **Kept.** Extended by D23: a line holds label data **or** a finished image (section 6). ADR 0046 item 8 is superseded by the inbox ADR (section 18) |
| M2 | Other apps park instead of printing. Grocy (after a shopping scan), later Kept, put items into the inbox via API or webhook. A routing rule per printer/integration decides "print now" vs "park in inbox"; **page (sheet) printers always park**, because a sheet must be loaded first | **Superseded by D1, D21, D22.** "Park instead of print" stays for *newly set-up integrations* (D1 builder's call: they default to the inbox, on any printer kind); "a routing rule per printer/integration" becomes the central rule set (section 7); **"page printers always park" is dropped**: it would change what Grocy does on a page printer today (labels go straight onto a sheet), which D1 forbids. A rule may park or print now on a page printer |
| M3 | Flow at the laser: load sheet, scan the sheet's QR, the inbox selection is applied onto that sheet | **Kept** (section 12.4) |
| M4 | Selection in the cart UI: checkbox per line; header "select all" tri-state; select all then untick some; deselect all in one click (header box when all are selected, plus an always-visible "Clear selection" while anything is selected); the print button names the count ("Print 7 of 12 labels"); only printed lines leave the cart, the rest stays; the sheet capacity check counts selected labels × copies; selection is per device, not part of cart data; the whole row toggles, 44 px targets, Space toggles | **Kept** (section 12.2) |
| M5 | Sheet preview shows the selected items placed on the sheet: rebuilt (debounced) on selection or copies change; cell number in the image plus a list "cell → item (app, name)" with two-way highlight; labels that do not fit shown as "next sheet"; used cells, new labels and the sheet ID stay distinct; cell numbers in their own colour (#249) | **Kept** (section 12.3) |
| M6 | Data freshness is a hub setting: `snapshot` \| `fresh` \| `fresh_with_fallback` (default). Every item always stores a snapshot; on fallback the print result and the job history flag "printed from snapshot". Per-integration override optional/later | **Kept.** Refined: only lines with a lookup source have fresh data; label lines without one and image lines always print as stored (section 10.1) |
| M7 | Manual "Refresh data": re-looks up all items without changing snapshots; marks changed items ("4 of 12 changed"), flags unreachable/deleted separately; per item before/after rendered label side by side plus a field diff with only the changed fields; Accept / Keep per item; "Accept all changes" without per-item confirmation and "Keep all"; the preview rebuilds after accepting; with `snapshot` this is the only way data changes. Accept is guarded by a version token from the refresh, `409` if data changed in between | **Kept** (sections 10.2, 12.5) |
| M8 | Idempotency key per enqueued item so retried webhooks never duplicate; inbox limits (max entries, expiry); an API key scope that may only enqueue, not print | **Kept** (sections 8.2, 13.1) |
| M9 | Notification "N labels wait for sheet printing" via #255 | **Kept**, wording widened because D1 lets any printer kind park (builder's call B17, section 11) |
| M10 | #188 is fixed first | **Satisfied**: webhook jobs reach the queue (`webhooks.py:145`) |
| M11 | Event → action rules are user-defined, per integration: per event type an action `none` \| park \| print now; target printer; template/format (content type now, designer layout later, no schema break). A newly connected integration parks every known event; no event prints automatically. Presets ship but are editable (Kept: created + moved park, updated none) | **Superseded by D1/D21**: one central ordered rule set with conditions on payload properties replaces per-event rows. "Action none" becomes the decision "do not print"; the tagged layout reference is kept (D21); "a newly connected integration parks, nothing prints automatically" is kept (section 7.5); the Kept preset becomes shipped preset rules of P5's Kept source |
| M12 | Grocy integration settings configure the Grocy label endpoint: target (inbox or a specific printer) and template/format; the `printer=`/`mode=` URL parameters are an optional per-call override | **Superseded in form by D1**: the Grocy settings become the Grocy **default** plus rules (section 9.1). The optional URL overrides are **not built** (builder's call B21): ADR 0059 allows no other URL parameter than the token, and the rule set covers the need |
| M13 | Separate lines when the code or a print-relevant field differs; merge into copies only for an identical label. Grocy: every stock entry has its own grocycode, so stock-entry labels are always separate lines | **Kept** (section 6.2). "Label per unit" needs no special case: it is one call per unit with its own grocycode |
| M14 | Limits: 500 labels (copies included) and 30-day expiry; a notification 3 days before expiry, never silent removal | **Kept** (sections 6.4, 11) |
| M15 | Read-only access may add to and select in the inbox, but not print | **Kept** (section 13.1) |
| M16 | Webhook default = park in the inbox, switchable per integration and event | **Kept for newly set-up integrations** (D21); an update keeps today's behaviour (D1). "Per event" is now "per rule" |
| M17 | Webhook call log in the hub: every call to a hub webhook is recorded and viewable: when, from where, the payload, what happened to it, and the final status of the job or inbox line it produced | **Kept** (section 9.3), for the routes that exist; later receivers use the same recorder |

### 5.2 Of the milestone design that P3 implements

D1 (one rule set), D21 (how rules work), D22 (UI proposals; the per-type defaults of #383 are rules, **mechanism only here**, UI in P5), D23 (image lines in the inbox data model; print path P5), D25 (mockups first for P2, P3, P6; an approved mockup gates the UI tasks, backend tasks may start earlier; ADRs before the merge that needs them). D6 (cut) only shapes the `cut` field (section 7.1). D2, D8, D9, D18 define the P5 receivers that will use the extension points of section 2.

## 6. Data model

All tables are new SQLModel tables with one Alembic migration each (section 16). Times are UTC.

### 6.1 `inbox_items`

| Field | Type | Meaning |
|---|---|---|
| `id` | UUID | Line id; the client's selection refers to it |
| `kind` | `label` \| `image` | D23: what the line holds |
| `source_app` | str ≤ 32, pattern `^[a-z][a-z0-9_-]{0,31}$` | Where the item comes from: an integration name known to `RULE_SOURCES` or the plugin registry, or `manual`. Validated in code, **not** a DB enum (builder's call B1: P4/P5 add sources without a migration) |
| `item_ref` | str ≤ 120, nullable | Identity of the item at the source (the lookup identifier for lookup lines, the grocycode `grcy:p:12` for Grocy label lines); null for `manual` |
| `refreshable` | bool | True when `(source_app, item_ref)` can be looked up again (lines added by lookup). False for lines built from a payload alone (Grocy label webhook), `manual` and image lines (builder's call B2) |
| `layout` | JSON, nullable | A **tagged layout reference**: `{"kind":"content_type","content_type":"qr_two_lines"}`; later `{"kind":"catalogue","layout_id":"…","layout_version":1}` (P6). Null for image lines. Validated by `LAYOUT_KINDS`; P3 accepts only `content_type` |
| `snapshot` | JSON, nullable | A `RawLabelData`-shaped object (title, primary_id, qr_payload, secondary, items, swatch) with its bounds. **Present for every label line** (M6). Null for image lines |
| `snapshot_at` | datetime | When the snapshot was captured or last accepted |
| `snapshot_complete` | bool | False when the snapshot holds less than a lookup would give: lines migrated from `localStorage` whose lookup failed (name only), and lines added while the source was down with display data only (section 8.2) |
| `snapshot_hash` | str | SHA-256 of the normalised snapshot (image lines: of the image bytes) |
| `image_id` | UUID, nullable | The row in `inbox_images` of an image line |
| `medium_key` | str ≤ 64, nullable | Image lines only: the medium the image was made for, `tape:<width_mm>`, `roll:<width_mm>` or `sheet:<sheet_type_key>`, checked against the native size at print time (D23, section 6.3) |
| `copies` | int 1 to 10 | Same bounds as `PrintOptions.copies` (`schemas/print_request.py`, the backend's own limit; the frontend's `MAX_COPIES` is a copy of it) |
| `cut` | str | `printer_default` in P3 (section 7.1); reserved for P5 |
| `version` | int, starts at 1 | Bumped by every write to the line (copies, snapshot accept, merge, claim). Guards print and accept against concurrent changes |
| `origin` | `ui` \| `webhook` \| `api` | Who added it |
| `origin_detail` | str ≤ 64, nullable | The integration (`grocy`) or the API key's name; never the key |
| `origin_rule_id` | UUID, nullable | The rule that parked the line (no foreign key: a rule may be deleted later); null when the integration default decided or for UI adds |
| `intended_printer_id` | UUID, nullable | The printer the decision named when it parked the line. A hint for the printer preselection and the notification, never a restriction |
| `claim_id`, `claimed_until` | UUID, datetime, nullable | A print in progress claims the line (section 8.4); expires after 5 minutes (a crash) |
| `created_at`, `updated_at` | datetime | |
| `expires_at` | datetime | `created_at` + `inbox.expiry_days`; a merge does not extend it (builder's call B3: a daily webhook cannot keep a line forever) |
| `expiry_warned_at` | datetime, nullable | When the 3-day warning for this line was raised |

### 6.2 Line identity (M13)

An add merges into an existing line only for an **identical label**: same `kind`, `source_app`, `item_ref`, `layout` and `snapshot_hash` (image lines: same image hash and `medium_key`). The copies are added (clamped to 10), `version` is bumped, the snapshot stays (it is the same). Anything else, including a new best-before text on the same Grocy product or a different `grocycode`, creates a **separate line**. `manual` lines follow the same rule. A refresh accept can make two lines identical; they are **not** merged afterwards (builder's call B4: an unrequested merge would surprise the selection).

### 6.3 `inbox_images`

| Field | Type | Meaning |
|---|---|---|
| `id` | UUID | |
| `item_id` | UUID | The line the image belongs to: foreign key to `inbox_items.id`, `ON DELETE CASCADE`, **unique** (a line owns at most one image; the database enforces it, B51) |
| `data` | BLOB | The finished image, PNG or JPEG as received (D23). No scaling, no re-encoding |
| `mime` | `image/png` \| `image/jpeg` | Detected from the bytes, not from the caller's header |
| `width_px`, `height_px` | int | Read from the image header before decoding |
| `sha256` | str | |
| `size_bytes` | int | |

Rules (builder's call B5): at most **1 MiB** per image (the 2 MiB request limit leaves room for base64); at most 8 megapixels (checked from the header, decode bombs refused before decoding; `Pillow.MAX_IMAGE_PIXELS` set); total of all image bytes at most `inbox.max_image_mib` (default 64); only PNG and JPEG; the bytes are verified with Pillow (`verify()`) before they are stored. PDF is rasterised by **P5's** endpoint before it calls `add_image_line`; P3 never sees a PDF. The hub never scales: at print time the pixel size must equal `native_size_px(medium_key, printer)` (tape and roll from `schemas/tape_geometry.py` `print_area_dots` and the strip length of the image; sheet from the cell size at the job dpi), else the line is `not_printable` with reason `image_size_mismatch` and the response names both sizes. `native_size_px` is written in P3 so that P5's `GET /printers` only publishes it.

In P3 nothing adds image lines through a public route (the generic `POST /api/v1/inbox/items` does not accept `image`), so no dead API surface ships: the table, the limits, the service function, the display and the expiry are tested through the service. Printing them waits for `IMAGE_PRINTERS` (P5); until then an image line is listed with a note and cannot be selected for printing (section 12.1).

### 6.4 Limits (M14)

| Setting | Default | Effect |
|---|---|---|
| `inbox.max_items` | 500, range 1 to 500 | Counts **labels**, copies included. More: `409 inbox_full`, nothing of the request stored (all or nothing) |
| `inbox.expiry_days` | 30 | A line older than this is removed by the cleanup task, never silently (section 11) |
| `inbox.expiry_warning_days` | 3 | When the expiry warning is raised |
| `inbox.idempotency_days` | 7 | Retention of idempotency records after the line is printed or removed |
| `inbox.max_image_mib` | 64 | Total image bytes |
| `inbox.freshness` | `fresh_with_fallback` | Section 10.1 |

All are settings of section `inbox` in the settings store (ADR 0049), shown on the Settings page under "Print inbox" (admin).

### 6.5 `inbox_idempotency`

`scope_key` (`<caller>:<key>`), `request_hash`, `item_id` (nullable), `outcome` (`parked`, `merged`, `printed`), `job_ids` (JSON, nullable), `created_at`. `<caller>` is the API key id; for a browser session the id of the key it was minted from; for an SSO session the SSO user; for the legacy shared secret the literal `webhook` (the webhook route's; it does not reach the inbox routes); for the Pangolin Basic bypass and a bootstrap session, which are one shared credential each, their `auth.source` (`pangolin-bypass`, `bootstrap`; B53); for the migration the device id (section 14.1). Kept `inbox.idempotency_days` after the line is printed or removed, so a retry after printing does not park again.

### 6.6 `inbox_state` and `inbox_refreshes`

`inbox_state` is a one-row table holding `revision`, incremented in the same transaction as every inbox write. It is persisted, not in memory, so a restart does not reset the counter that clients compare (the hub is one process, ADR 0047; the 60 s preview cache, the duplicate windows and the refresh lock are in memory per process and would need a shared store before the hub could scale out).

`inbox_refreshes` is short-lived: one row per "Refresh data" run (`id`, `created_at`, `expires_at` 15 minutes) with per line `item_id`, `item_version` at refresh time, `status` and, for `changed`, the candidate snapshot. Accept writes the candidate the user saw, never data from the client. Rows are deleted at expiry.

### 6.7 Rule tables and the call log

Section 7.2 (`integration_print_defaults`, `print_rules`) and section 9.3 (`webhook_calls`).

## 7. The rule set

### 7.1 Vocabulary

**Integration** (rule source): a short name registered in `RULE_SOURCES`: `grocy` in P3; `kept`, `snipeit`, `spoolman`, `fridge_assistant` from P5.

**Properties**: the facts about an incoming label that a rule can test. Each source declares them with a type (`enum`, `text`, `number`, `bool`) and, for enums, the choices. A source's `extract_properties` is the **only** place a payload becomes properties; the receiver and the rule tester call the same function.

**Condition**: `{"property": "label_type", "op": "is_one_of", "value": ["stock_entry", "product"]}`. All conditions of a rule must hold (AND). OR is written as two rules (D21).

| Property type | Operators |
|---|---|
| `enum` | `is`, `is_not`, `is_one_of`, `is_none_of` |
| `text` | `is`, `is_not`, `is_one_of`, `is_none_of`, `contains`, `starts_with`, `is_set`, `is_not_set` (text compares case-insensitively after NFC; no regular expressions: a caller-chosen text and a user-written pattern together are a denial-of-service risk, builder's call B6) |
| `number` | `is`, `is_not`, `lt`, `le`, `gt`, `ge`, `is_set`, `is_not_set` |
| `bool` | `is` |

At most 8 conditions per rule, a value list of at most 50 entries, a text value of at most 120 characters.

**Print decision**:

```json
{
  "target": "print_now" | "inbox",
  "printer": "<printer slug>" | null,
  "sheet_type": "<sheet type key>" | null,
  "layout": {"kind": "content_type", "content_type": "qr_two_lines"} | null,
  "cut": "printer_default",
  "copies": 1
}
```

**Outcome**: `{"kind": "skip"}` ("do not print", D21) or `{"kind": "print", "decisions": [ … ]}` with one to four decisions (two labels per new spool is two decisions or `copies: 2`; four is a generous bound, builder's call B7).

**Layout kinds** (`LAYOUT_KINDS`): P3 registers `content_type` (the value is one of the integration's offered content types). A rule or default naming an unregistered kind is refused `422 layout_kind_not_supported`. A layout is stored as a tagged object so that P6's catalogue (`catalogue`) fits without a migration (D21).

**Cut**: `cut` exists in decisions and lines so that P5 needs no migration. P3 accepts `printer_default` only (`422 cut_not_supported` otherwise) and the editor shows no cut control; D6's "half/full, only for printers with a half cutter, precedence job > rule or default > printer default" is P5's (builder's call B8). Until then every print follows `resolve_half_cut` (ADR 0035) unchanged.

### 7.2 Storage

**`integration_print_defaults`**: one row per integration (`integration` primary key, `decision` JSON (exactly one decision, all of `target`, `layout` set), `version`, `updated_at`). **No row means the preset default**: `{"target": "inbox", "printer": null, "layout": <the source's first content type>, "copies": 1}` (D1 builder's call: a newly set-up integration parks, on any printer kind). A default is never `skip`: an integration that should deliver nothing is switched off (for Grocy: `integrations.grocy.label.enabled`).

**`print_rules`**: `id` (UUID), `integration`, `position` (int, dense 0..n-1 **per integration**: rules of different integrations never compete, so one global order adds nothing, builder's call B9), `name` (≤ 80, optional; an automatic sentence is shown when empty), `enabled`, `conditions` (JSON list), `outcome` (JSON), `source` (`user` \| `migration` \| `preset`), `version`, `created_at`, `updated_at`. Every change to a rule or a default bumps `version` of the integration's default row (created on first write if absent), which is the optimistic-concurrency token of the whole integration's rule list (`409 rules_changed`).

### 7.3 Evaluation

`evaluate(integration, properties)`:

1. Load the integration's enabled rules by `position`; the **first** rule whose conditions all hold wins. A rule with no conditions matches everything; rules below it are shown as unreachable (a lint, not an error, builder's call B10).
2. No match: the integration's default decision applies as a `print` outcome.
3. `skip`: nothing is stored, printed or recorded as a job; the receiver answers `202` with outcome `skipped`.
4. `print`: resolve each decision against the default. A null field inherits **as a unit**: if the decision names a `printer`, it uses its own `sheet_type` (no inheritance); if `printer` is null it takes the default's `printer` **and** `sheet_type` together (the target-is-a-unit rule of #281 R-281-13, so a printer is never paired with another target's sheet type). `layout` null takes the default's. `copies` is the decision's own.
5. A final `printer` of null on `print_now` is the first enabled tape printer (maintainer ruling on #281); on `inbox` it means "no intended printer".

A property that is missing from the payload makes `is_set` false and every other operator false: a condition on a missing property does not match, so "unknown" never falls into a rule by accident (builder's call B35).

**Execution** (`execute`), per decision, independently:

- `inbox`: `add_label_line(...)`, merge or new line, `origin = webhook`, `origin_rule_id`, `intended_printer_id` (resolved printer or null). Parking never checks `allowed_printer_ids` (nothing prints) and never asks the printer anything.
- `print_now`: the **existing** path with its existing errors, unchanged: unknown printer slug 503 before the access check, `check_printer_access` 403, disabled printer 503 `grocy_label_printer_unavailable`, page printer without a valid sheet type 503 `grocy_label_sheet_type_unavailable` (tape: `accept_deferred_job`; page printer: `GrocySheetLabels.accept`). An offline printer fails the job, as today. A print-now decision is **not** turned into a park when the printer is unusable (M11's old fallback is dropped: upgrade keeps today's behaviour, builder's call B11).

The answer of a route is built from all decisions (section 9.1). A content error of the label (unreadable body, invalid Grocycode, wrong name field) never parks: it is recorded as today (`failed` job on the print-now target of the default decision) or, when no decision would print now, answered `202` with outcome `rejected` and recorded in the call log.

### 7.4 What each existing integration exposes

| Integration | Delivered in | Properties (P3) | Layouts offered |
|---|---|---|---|
| `grocy` (label webhook) | P3 | `label_type` (enum: `product`, `stock_entry`, `chore`, `battery`, `recipe`), `name` (text: the name field of the code's type), `entity_id` (number: second field of the Grocycode, the product, chore, battery or recipe id) | `qr_only`, `qr_one_line`, `qr_two_lines`, `qr_three_lines` (`GROCY_LABEL_CONTENT_TYPES`) |

`due_date` is **not** a property: Grocy sends a localised display string, not a date. P5 will declare, from the milestone design, for Snipe-IT `category`, `company`, `location`, `status_label` (D1, D8); for Spoolman `event` (`added`, `updated`), `location`, `material`, `vendor` (D1, D9); for Kept `event` (`thing.created`, `thing.moved`, `thing.updated`, …) (D2); for Fridge Assistant `label_size` (D18). These are the owners' lists and may change; P3 only fixes the mechanism.

### 7.5 Defaults, presets and upgrade (D1, D21)

- **Update to 1.9.0**: Grocy's label settings become Grocy's default plus rules by one migration (section 14.2). What a Grocy label does before and after is identical, per label type: same printer, same sheet type, same content type, print now.
- **Newly set-up integration**: no default row, so the preset default parks in the inbox on any printer kind. Nothing prints until the user changes the default or adds a print-now rule (M16, D21).
- **Presets**: a source may ship preset rules (`source = preset`), created when the integration is first set up, editable, deletable, restorable by "Restore the preset rules" in the editor. P3 ships none (Grocy has the migrated rules); P5's Kept source ships "created: inbox, moved: inbox, updated: do not print" (the old M11 preset).

### 7.6 API

All routes under `/api/v1/print-rules`, scope `admin` (they expose configuration), the envelope `{error_code, error_message, error_detail?}`, validation errors name field paths only.

| Route | Effect |
|---|---|
| `GET /print-rules` | Everything the rules page needs in one answer: per integration its display name, properties, layouts, `version`, default (or `preset: true`), rules in order, and the registered layout kinds |
| `PUT /print-rules/{integration}/default` | Body `{version, decision}`; replaces the default |
| `POST /print-rules/{integration}/rules` | Body `{version, rule}`; appends or inserts at `position` |
| `PATCH /print-rules/{integration}/rules/{id}` | Body `{version, rule}` |
| `DELETE /print-rules/{integration}/rules/{id}?version=` | |
| `PUT /print-rules/{integration}/order` | Body `{version, ids:[…]}`; must name every rule of the integration exactly once |
| `POST /print-rules/test` | Body `{integration, properties}` **or** `{integration, payload}` (the raw webhook body, run through `extract_properties`). Read-only: prints nothing, parks nothing, writes nothing. Answers the extracted properties; for each rule in order whether it matched and, if not, the first failing condition; the winner or "default"; the resolved decisions (target, printer name, sheet type, layout, copies); and **warnings** (printer disabled or missing, page printer without a valid sheet type, unknown layout, unreachable rules) |

Validation refuses: an unknown integration, property or operator for the property's type; a value of the wrong type; a printer slug or sheet type that does not exist (archived sheet types are refused for new writes and only warned about when already stored); `print_now` with a page printer and no resolvable sheet type; more than 100 rules per integration; a stale `version` (`409 rules_changed` with the current version).

## 8. Inbox API

All routes under `/api/v1`, errors in the hub's envelope; scope `inbox` as defined in section 13.1.

### 8.1 Reading

`GET /inbox` (`read`):

```json
{
  "revision": 42,
  "items": [{
    "id": "…", "kind": "label", "source_app": "grocy", "item_ref": "grcy:p:12",
    "layout": {"kind": "content_type", "content_type": "qr_two_lines"},
    "copies": 2, "title": "…", "snapshot": {"title": "…", "primary_id": "…"},
    "snapshot_at": "…", "snapshot_complete": true, "refreshable": false, "version": 3,
    "origin": "webhook", "origin_detail": "grocy", "intended_printer_id": "…",
    "created_at": "…", "expires_at": "…", "expires_in_days": 27
  }],
  "limits": {"max_items": 500, "expiry_days": 30},
  "freshness": "fresh_with_fallback",
  "summary": {"lines": 12, "labels": 19, "waiting": 9, "expiring_soon": {"count": 2, "labels": 3}}
}
```

An image line has `kind: "image"`, `image: {mime, width_px, height_px, size_bytes}` and no snapshot; `GET /inbox/items/{id}/image` (`read`) returns the bytes with the stored `Content-Type`, `Content-Disposition: inline`, `X-Content-Type-Options: nosniff` and a `Content-Security-Policy: sandbox` header. Order: `created_at` ascending. Pagination follows ADR 0051 only if the 500-label cap ever grows; with at most 500 lines the list is one answer (builder's call B12). `revision` is the hub-wide counter of section 6.6.

### 8.2 Adding

`POST /inbox/items` (scope `inbox`, which `read`, `print` and `admin` also satisfy):

```json
{ "items": [
  {"layout": {"kind": "content_type", "content_type": "qr_two_lines"}, "copies": 1,
   "lookup": {"app": "grocy", "identifier": "17"}, "idempotency_key": "evt-…"},
  {"layout": {"kind": "content_type", "content_type": "text_one_line"},
   "data": {"title": "…"}, "idempotency_key": "…"}
]}
```

- 1 to 50 items per request (builder's call B13: lookups of one request stay inside a caller's timeout). Each has `lookup`, `data`, or both. `data` alone is stored as `manual`. For `lookup` the server looks the item up **now** (through the lookup gate and one request deadline) and stores the result as the snapshot, `refreshable: true`. `data` sent with `lookup` is display data used only when the source cannot be reached.
- **Source down at add**: display data present: the line is parked from it with `snapshot_complete: false` and `refreshable: true`; reference only: the whole request is refused `503 integration_unavailable` with `Retry-After: 30` and nothing is stored. All or nothing per request.
- `idempotency_key` 1 to 128 printable ASCII characters; an `Idempotency-Key` header means the same for single-item requests. Without a key, the same `(caller, request hash)` within 60 seconds is a duplicate.
- Response `200`: `{ "revision": 43, "results": [{"index": 0, "outcome": "parked"|"merged", "item_id": "…", "duplicate": false}] }`. It never contains the stored snapshot (an enqueue-only key must not read inventory data back).
- Errors: `409 inbox_full`, `409 inbox_image_budget` (an image line would take the images of the inbox over `inbox.max_image_mib`; nothing of the request is stored), `409 idempotency_conflict` (same key, different body; names the `index` only), `422 invalid_request`, `422 integration_unknown_app`, `422 layout_kind_not_supported`, `404 app-lookup-not-found` (with `item_index`), `503 integration_unavailable`, `503 integration_not_configured`, `429` (per-key rate limit).

### 8.3 Changing and removing (`print` scope)

`PATCH /inbox/items/{id}` (`{version, copies}`), `DELETE /inbox/items/{id}?version=`, `POST /inbox/remove` (`{items:[{id,version}]}`), `DELETE /inbox` (`{revision}`, the cart's "Empty"). A stale version gives `409 inbox_item_changed` with the current line in `error_detail`; a missing line `404 inbox_item_not_found`. Read-only access may add and select but not change or remove (M15; an add is harmless, a removal can take away what someone else parked).

### 8.4 Printing from the inbox (`print`)

The client sends line ids and versions; the server resolves the data per the freshness setting, flags fallbacks and removes printed lines. A client-side build could not do the last two reliably (builder's call B14).

**Tape**: `POST /inbox/print/{printer_key}` with `{items:[{id,version}], half_cut_override}`. Resolves each line (section 10.1), submits **one batch** through `dispatch_batch` (the batch route's path, so ADR 0062's confirmation and the 50-label sub-jobs apply), passes `source_app`, `item_ref` and `data_source` as internal keyword parameters of `submit_batch_job`/`dispatch_batch` so the job payload keeps them instead of `manual` (the public `/batch` schema and `schema.gen.ts` do not change, builder's call B42), and answers the batch response plus per item `data_source` (`fresh`, `stored`, `snapshot`, `snapshot_fallback`). Additional errors: `409 inbox_item_changed`, `409 inbox_item_printing`, `409 media_kind_mismatch` (IPP printer), `422 selection_too_large` (more than 500 labels after copies; `error_detail {labels, max}`), `422 nothing_printable` (sheet preview and print: every selected line is set aside as `not_printable`, so nothing can be placed), and for an unprintable image line `422 image_lines_not_printable` until P5.

**Sheet**: `POST /inbox/sheet/preview/{printer_key}` (`read`, writes nothing) and `POST /inbox/sheet/print/{printer_key}` (`print`):

```json
{ "items": [{"id": "…", "version": 3}],
  "placements": [{"sheet": "L4736-0012", "cells": "first_free", "skip": []}],
  "tray": null, "expected_cells": null }
```

- Lines expand into one `SheetItem` per copy, in the order sent, with raw `data` (the stored or freshly looked-up snapshot), `source = source_app`, `ref = item_ref`, `purpose = title`, so the sheet records the same purpose and reference a lookup item gets today.
- **Overflow**: the route plans all items; on `409 insufficient_cells` it reads `free_cells` from the error (`sheets/errors.py:347`) and plans again with the first `len(free_cells)` items. The rest is the leftover list **`next_sheet`**; the route never adds a second placement for it (builder's call B15, kept from the old design). `next_sheet` may hold **part of a line**: the first `n` copies are placed, the remaining `m − n` are leftover. Leftover lines stay in the inbox and stay selected.
- **Content type against sheet type** is checked at preview and print time, never when a line is added. A line the sheet type cannot render goes to `not_printable` with a reason (`content_type_not_supported`, `unavailable`, `image_size_mismatch`, `image_print_not_available`) and the rest is placed.
- The preview is the existing `SheetPreview` plus `item_map` (per expanded index `{inbox_item_id, copy, source_app, title}`), `next_sheet`, `not_printable` and `data_sources`.
- The print takes `expected_cells` from the preview as today (`409 plan_changed`), prints only the placed labels and leaves `next_sheet` and `not_printable` lines. A **partly placed line** is not removed: in the same transaction that removes the fully printed lines after the queue accepted the job, its `copies` drops to the unplaced remainder and its `version` is bumped (builder's call B40), so the next scan offers exactly what is left. A partial print (`502 print_interrupted`) removes only the copies whose pages were queued, now on the server.
- **Claims and locking** (builder's call B16, a database version of the old design's in-memory claim): under `write_transaction` the server checks the sent versions (stale: `409 inbox_item_changed`, nothing queued) and **claims** the lines (`claim_id`, `claimed_until` = now + 5 minutes), copies them, and commits. A line already claimed answers `409 inbox_item_printing`, so two devices printing the same lines print them once. **No network lookup and no render runs inside the write transaction.** Then it resolves, renders and submits. After the queue accepted, it removes the printed lines in a second brief transaction guarded by version and claim; a line changed meanwhile stays and is listed under `kept_changed`. The claim is released on every exit path and expires after 5 minutes (a crash). Copies edits and removals of a claimed line proceed; the print then reports the line under `kept_changed`.
- Removal happens when the hub **accepts** the print (`202`), not when the printer reports it done (unchanged semantics, ADR 0062): a job that fails later is retried from the job history. A crash between the queue and the removal leaves a printed line in the inbox and never loses an unprinted one.

### 8.5 Refresh and accept (`print`)

`POST /inbox/refresh` (`{item_ids?}`, default all): looks every **refreshable** line up again (through the lookup gate and one deadline, at most one running refresh per hub, `409 refresh_running`), writes **no** snapshot, creates an `inbox_refreshes` row and answers `{refresh_id, expires_at, summary:{total, changed, unchanged, unavailable, deleted, no_source}, items:[{item_id, item_version, status, changes:[{field, before, after}]}]}`. `changes` lists only fields whose value differs (list rows compared per row); `unavailable` is a source failure or unreachable; `deleted` is the plugin's not-found; `no_source` is a non-refreshable line (builder's call B18). `GET /inbox/refresh/{refresh_id}/items/{item_id}/render?side=before|after&printer=<key>&sheet_type=<key>` (`read`) returns the PNG of the stored or candidate data (like `POST /api/v1/render/preview`; for a page printer as one cell of the given sheet type), so the client never handles candidate data. `POST /inbox/refresh/{refresh_id}/accept` (`{items:[{item_id,item_version}]}` or `{all:true}`) writes the candidate of each named `changed` line as its snapshot, sets `snapshot_at` and bumps `version`; `all: true` takes exactly the `changed` lines. A line whose `version` differs from the recorded one: `409 inbox_item_changed`, **nothing** written; `409 refresh_expired`; `404 refresh_not_found`; `422 not_changed`. "Keep" is client-only.

### 8.6 Import (migration)

`POST /inbox/import` (`read`): the old `localStorage` shape `{app, id, name, content_type, copies}`, at most 500 lines. Section 14.1.

## 9. Webhooks

### 9.1 Grocy's label webhook through the rule set

The route stays at `POST /api/v1/webhook/grocy/label`, with its token handling (ADR 0059), body limit, 1.5 s budget and error behaviour **unchanged**. What changes is the middle:

1. After the token, the switch (`integrations.grocy.label.enabled`), media type and body read, the route calls `GrocyRuleSource.extract_properties(document)`: `label_type` from the code (as `_target_type` does today, `product` when the code is unreadable), `name`, `entity_id`.
2. `evaluate("grocy", properties)` and `resolve(...)`.
3. For each decision `execute`: `inbox` parks a label line built from the payload alone (`source_app = grocy`, `item_ref = grocycode_ref(code)`, `refreshable = false`, snapshot = `to_raw_label()`), `origin = webhook`, `origin_detail = "grocy"`; `print_now` runs today's tape or page-printer path with the layout and sheet type of the decision.
4. The answer stays `202` and gains, additively, `outcome` (`printed`, `parked`, `mixed`, `skipped`, `duplicate`, `rejected`), `item_ids`, and `job_ids`; **`job_id` stays** (the first job, `null` when nothing printed now; today's required field becomes nullable, builder's call B19: Grocy ignores the body).
5. A repeat of the same body by the same key within 10 seconds is a `duplicate` for **parked** decisions and changes nothing (builder's call B20: Grocy never retries, but a double click or two tabs happen; print-now keeps today's behaviour). Beyond 10 seconds an identical label merges into the existing line's copies (M13).

Grocy sends no stock-entry data, so there is nothing to enrich in the background; the old design's enrichment, `details` parsing, form decoding and CORS setting are not built. `due_date` stays line 3 of a stock-entry label exactly as today.

The setup panel of the Grocy `labels` tab keeps the generated configuration block (`grocyConfigBlock`) and the "dedicated key" advice (ADR 0059 item 10). Its content changes from a per-type table to the integration default (section 12.6) and a summary of the Grocy rules.

### 9.2 The other webhook routes

`POST /api/v1/webhook/spoolman` and `POST /api/v1/webhook/grocy` (legacy JSON, `X-API-Key`) are **not** changed: they still print now on the first enabled tape printer. Rerouting them breaks the "update changes nothing" anti-goal and Spoolman's own event stream replaces the former in P5 (builder's call B22). Their calls are recorded in the call log. P5 decides their fate.

### 9.3 Webhook call log (M17)

Every request to `POST /api/v1/webhook/grocy/label`, `/webhook/grocy`, `/webhook/spoolman` and every `POST /api/v1/inbox/items` made with an API key gets **one record**, rejected requests included (401, 403, 413, 415, 422, 429, 503). Recording is done by **one ASGI middleware scoped to the webhook route prefixes** (`/api/v1/webhook/`, `/api/v1/inbox/items`), placed **outside** the global body-limit middleware (`api/body_limit.py`), so a call the limit refuses (413) and a call the route refuses before any handler runs (401, 415, 429) are recorded with their final status like any other (builder's call B39). For a call refused before its body was read, **no body is stored**: only the declared size class (`≤ 1 KiB`, `≤ 64 KiB`, `≤ 1 MiB`, `> 1 MiB`) and an allow-list of headers (content type, content length, user agent, forwarded-for after the trusted-proxy resolution); secrets and tokens in the path or query are redacted exactly as ADR 0059 does (the `redact_query.py` helpers). `webhook_calls.record(...)` stays the one function a handler calls to add what only it knows (rule id, produced lines and jobs); the middleware writes the row, the handler enriches it.

| Field | Content |
|---|---|
| `id`, `received_at` | |
| `route`, `integration`, `rule_id` | e.g. `grocy/label`, `grocy`, the rule that decided (null for the default or when none) |
| `source_ip`, `user_agent` | after the trusted-proxy resolution the hub already uses; user agent cut to 200 characters |
| `key_id`, `key_name` | which key authenticated; **never the key, the token or its prefix beyond what the key list already shows**; null for rejected calls |
| `content_type`, `body_bytes` | |
| `payload` | the parsed body as JSON, **redacted** (below), at most 32 KiB, `payload_truncated` when cut; for a rejected call from an unknown source at most 2 KiB |
| `http_status`, `outcome`, `reason` | what the hub answered |
| `duration_ms` | useful against Grocy's 2 s budget |
| `inbox_item_ids`, `job_ids` | what the call produced |
| `response_body`, `redacted_paths` | the hub's own answer (at most 2 KiB) and the paths the redaction replaced |

The final status (still parked, printed on sheet X, failed with reason Y, expired, removed) is **not copied**; the viewer joins it live from the inbox line or the job, so a record never goes stale.

**Redaction is built in**, not a filter applied afterwards: fields named `token`, `key`, `secret`, `signature`, `password` or ending in one of them become `"[redacted]"` before the record is written; the query string is stored without `token`; any value in the shape of a hub key becomes `lh_pat_***` (the helper of `redact_query.py`). **Retention** (builder's call B23): 14 days or 2000 records, whichever comes first, enforced at write time; records without a key id have their own cap of 500, so an unauthenticated flood never evicts the authenticated history. **Access**: admin only. **API**: `GET /api/v1/admin/webhook-calls` (filters: integration, outcome, time range; list page per ADR 0051), `GET …/{id}`; and, last and cuttable (builder's call B36), `POST …/{id}/replay` for a record rejected for a configuration reason (503 printer unavailable, sheet type unavailable): it re-runs the stored payload through the **current** rules, needs a confirmation in the UI, refuses a record whose redaction replaced a non-credential field, and links the new record to the old one. No replay for authentication failures.

## 10. Data freshness, refresh and diff

### 10.1 `inbox.freshness` (M6)

| Setting | At print and preview time, for a **refreshable** line |
|---|---|
| `snapshot` | No lookup; the stored snapshot prints; the integration is not called. `data_source = snapshot` |
| `fresh` | Lookup; on failure or not-found the print is refused with the integration's error, as the batch route does today. `data_source = fresh` |
| `fresh_with_fallback` | Lookup; on `integration_lookup_failed`, `integration_not_configured` or not-found the snapshot prints and the line is flagged `snapshot_fallback` |

Lines that are **not** refreshable (Grocy label webhook, `manual`, image lines) have nothing to look up under any setting: they print as stored and report `data_source = stored`, which is not a fallback and gets no warning (builder's call B2). A fresh lookup at print time does **not** overwrite the snapshot; only an accept (section 8.5) or a re-add does. A `snapshot_complete: false` line prints its name only under `snapshot` or on fallback, and the UI warns on the line. The preview resolves data like the print; lookups made for a preview are cached per `(app, ref)` for 60 seconds, **failures too**, so debounced re-previews do not hammer the source; the print always looks up again. Under `fresh` a preview marks a failing line `not_printable` (`unavailable`) and renders the rest.

The flag reaches three places: the print response (`data_sources`), the job row (a new nullable column `jobs.data_source` with `fresh`, `stored`, `snapshot` or `snapshot_fallback`, an additive migration whose downgrade drops it, ADR 0034; a sheet page job holds several lines and stores the worst value of its cells, `snapshot_fallback` > `snapshot` > `stored` > `fresh`, and the value per cell in its payload), exposed on the job APIs as `printed_from_snapshot: bool` plus the reason, and a "Printed from snapshot" badge in the job list. A per-integration override would be `inbox.freshness.<app>` with the hub setting as fallback; not built.

### 10.2 Refresh and diff

Section 8.5 for the API, section 12.5 for the screens. Only refreshable lines can change; `manual`, Grocy-label and image lines report `no_source` and are counted as unchanged in the summary sentence. Field labels in the diff come from a fixed mapping per source with the key as a fallback (builder's call B24).

## 11. Events and notifications

- **Channel and events** (builder's call B25): a new SSE channel `inbox`, subscribed for every `read` caller in `events_v1.py` (no printer restriction, like `sheets`). Event `inbox.changed`: `{revision, reason: added|updated|removed|printed|expired|accepted|snapshot, item_ids, lines, labels, waiting}` (`snapshot` is the one frame that ends the snapshot on connect, `item_ids` empty: it reports the counts and is no change); **no titles or data** (clients refetch `GET /inbox`; upstream text stays out of the event log and metrics). `inbox.expiring`: `{lines, labels, earliest_expires_at}`. The snapshot on connect carries the current counts so a reconnect resyncs. `frontend/src/api/events.ts` maps both to invalidation of the inbox query.
- **Notification centre**: it is derived in the browser (section 4), so the inbox adds one input to `deriveNotifications`: the `summary` of `GET /inbox`. Entries (kind `inbox`, target `/cart`): `inbox:waiting:<labels>` "N labels wait in the print inbox" (info; `waiting` counts labels of lines with `origin != ui`: what other apps parked, builder's call B17); `inbox:expiring:<labels>` "N labels expire in 3 days or less" (warning). A changed count is a new entry id, as the centre's convention has it. Removal at expiry is not derivable from the remaining data, so the hub writes a one-time **notice** `inbox_expired` (builder's call B38) (`{count, at}`) into `internal.notices`, which `GET /api/v1/notices` already serves; an older image skips a notice kind it does not know (`_parse`, `notices.py:33-40`), so the way back is safe. `SheetTypeNotice` gains the kind and an optional `count` (additive).
- **Expiry** (M14): once a day the cleanup task marks lines whose `expires_at` is at most 3 days away (`expiry_warned_at`) and publishes `inbox.expiring`; at expiry it removes the lines, publishes `inbox.changed reason=expired` and writes the notice. A line never disappears without one of the two. Lines carry an "Expires in N days" badge. `GET /inbox` gives `expires_in_days` per line and `summary.expiring_soon`, which the separate daily-report issue will consume.
- The cart icon badge counts **lines** (ADR 0046 item 9) from the server list.

## 12. UI

Design skills for the build: `taste-skill:design-taste-frontend` and `emil-design-eng` for the cart, the rules pages and the diff; `break-ui` for long names and many lines; `mobile-native` for the phone flow and the on-screen keyboard; `impeccable:impeccable` for acceptance. English and German for every string, counts through `plural`.

### 12.1 Cart page (`/cart`, `CartPage.tsx`)

The page keeps its structure; data comes from `GET /inbox` through TanStack Query, kept current by `inbox.changed`. `useCart()` keeps its shape where it can (`items`, `add`, `remove`, `setCopies`, `clear`, `print`) so the item view's "Add to cart" swaps its implementation only. Per line: checkbox, name (a link to the hub's own item view by `(app, item_ref)`, **never** to upstream text), app and id, origin badge ("from Grocy" for `webhook`), copies, Remove, badges ("Changed", "Source unreachable", "Deleted at source", "Expires in N days", "Incomplete", "Image 696 × 306 px"). Copies changes are sent debounced with the line's `version`; a `409` refetches and keeps the user's value in the field with a note. Image lines show a small thumbnail (`GET …/image`, `<img>` with the fixed `alt`), are shown with "Printing images arrives with the compatible endpoint" and a disabled checkbox until `IMAGE_PRINTERS` has an entry. Read-only sessions see the list, can add and select, and get no print button, copies fields or Remove (M15); the page says that printing needs a print key.

### 12.2 Selection (M4)

Checkbox per line; header checkbox tri-state (all selected: it clears); "Clear selection" visible while anything is selected; the whole row toggles (not the name link, copies field or Remove), 44 px targets, Space toggles a focused row, the list is one tab stop with arrow keys between rows (roving focus, builder's call B26). The print button names count and total in labels, copies included: "Print 7 of 12 labels", "Print 12 labels"; disabled with nothing selected, and disabled with the reason ("At most 500 labels per print") above 500. The sheet capacity check counts selected labels × copies. **Where it lives**: `localStorage` key `lph.inbox.selection`, a set of line ids pruned to existing ids on every fetch; never sent except as the id list of a print or preview. **Defaults** (builder's call B27): with no stored selection all lines are selected (today the whole cart prints); lines that arrive through SSE are **not** selected, so a webhook during the preview cannot add a label to a print the user already looked at.

### 12.3 Sheet preview (M5)

`SheetSection` takes the selected lines and calls the inbox preview. It rebuilds, debounced, when the selection, a line's copies or an accepted snapshot changes. The page image shows the cell number on each new cell; the list beside it reads "Cell 14 → Grocy · Oat milk" (`item_map`), numbered copies "Oat milk (2/3)". Two-way highlight (hover/focus; tap on touch). `next_sheet` labels are listed under "Next sheet", not dropped and not an error; a partly placed line reads "n of m copies" (the placed copies sit on this sheet, the remainder here); they stay in the inbox and stay selected. `not_printable` lines are listed under "Not printable here" with the reason. Used cells, reserved and unconfirmed cells, new labels, the sheet ID and the feed mark stay distinct; cell numbers use the token of #249 and the legend "1 = cell number (not printed)". The print button counts placed labels only ("Print 9 of 12 labels onto L4736-0012"). A small "snapshot" marker shows lines that would print from the snapshot.

### 12.4 Scan to sheet (M3)

The sheet resolver (`resolver.ts:55`) is synchronous and cannot read the inbox, so it keeps resolving to `/sheet/{code}`; **the sheet page** gets a prominent "Print the inbox onto this sheet (N labels)" action when the inbox is not empty, linking to `/cart?sheet=<code>` (already the link at `SheetDetail.tsx:326`). On `/cart?sheet=<code>` the printer picker preselects the page printer that last printed onto this sheet, else the lines' `intended_printer_id`, else the only usable page printer. The scan offers **all** inbox lines whatever their intended printer; lines the sheet type cannot render are "not printable here". The preview shows the current selection on that sheet immediately; one more tap prints. A discarded, full or unknown sheet keeps today's notes in `SheetSection`. (Changing the resolver to jump straight to the cart was the old design's choice; the extra tap through the sheet page keeps the sheet's own status, notices and tray information in view, builder's call B28.)

### 12.5 Refresh and diff (M7)

"Refresh data" on the cart page (print scope). While it runs lines show a spinner; then a summary "4 of 12 changed · 1 unreachable · 1 deleted at the source". Opening a changed line shows **before and after as rendered labels side by side** (stacked on phones) from the render route, then a field diff with only the changed fields (old struck through, new highlighted), per line "Accept"/"Keep", at the top "Accept all changes" (no per-item confirmation) and "Keep all". After an accept the preview rebuilds. A `409` says "This item changed since the refresh. Refresh again." and offers the button. With `snapshot` the page explains that refreshing is the only way data changes; with the fresh modes, that the print uses current data anyway and the refresh lets you see it first. Values are text nodes; long values wrap (`overflow-wrap: anywhere`).

### 12.6 Rules, tester, default tab, call log (settings, admin)

**Where things live, and why** (builder's call B29; the rules API is `admin` and `GET /print-rules` answers the whole page in one call, B34):

- **One central page `/settings/rules`** (a settings child route like `/settings/integrations`): the ordered rule list **grouped by integration**, the rule editor, and the tester. D1 and D21 make the rule set one central thing with an explicit order; a rules editor hidden in each integration page would scatter it, hide that the first match wins, and make the tester (which spans every integration) homeless. Routes: `/settings/rules` (list), `/settings/rules/test` (tester), `/settings/rules/$integration/$rule` (editor, `new` creates; a real route, not a dialog, so a phone keyboard, reload and back behave).
- **The integration's own page** (P2) keeps the **default** and the setup, because a person arrives there with the question "what happens to Grocy labels?": for Grocy the existing `labels` tab (id kept, B37; D60: tab addresses are a stable contract) shows the enable switch, the **default decision** (target, printer, sheet type when the printer is a page printer, layout), the generated Grocy configuration block and key advice (ADR 0059 item 10), a read-only ordered **summary of this integration's rules** with "Edit rules" linking to the central page filtered to it, and the last five calls with a link to the call log. P5 adds the same default section to its integrations' tabs (the milestone design names an `automation` tab for #384, #368, #383).
- **Call log**: `/settings/webhook-log` (admin) with filters, detail view (payload rendered as text, the answer sent, links to the produced line or job) and the replay action; a filtered view per integration is the "last calls" block above.

**Rule list**: per integration a collapsible group (name, count, "Add rule"); each row has a drag handle **and** move up/move down buttons (keyboard and touch), an enable switch, the rule's summary sentence ("Grocy · label type is stock entry · print now on *Printer A*, layout *3 lines*") or its name, and badges ("Migrated from Grocy label settings", "Preset", "Never reached"). The default is the last row of each group, labelled "Otherwise", not draggable.

**Rule editor**: name (optional); conditions (property dropdown → operator dropdown typed by the property → value control typed by the property: enum multi-select, text, number); "Add condition"; the outcome as a segmented control "Print" / "Do not print"; for "Print", a list of 1 to 4 decisions each with target (Print now / Print inbox), printer ("Integration default" or a printer), sheet type (only for print now on a page printer), layout ("Integration default" or an offered layout), copies. A live sentence at the bottom restates the rule; "Test this rule" opens the tester prefilled. Validation text per field; save is disabled with the reason. With the on-screen keyboard open the focused field and the Save/Cancel bar stay visible (mobile-native rule).

**Tester**: integration; input mode **Sample values** (a form from the property definitions), **Paste payload** (the raw body, run through `extract_properties`; for Grocy the JSON Grocy sends) or **From call log** (choose a recorded call). Output: the extracted properties; the rules in order with a match or the first failing condition each; the winner or "default" highlighted; the resolved decisions in words; warnings (printer disabled, sheet type missing, unreachable rule). It prints and parks nothing and says so.

### 12.7 Mobile

At 390 px the cart is one column: lines with the checkbox at the leading edge, a sticky bottom bar with the selection count, "Clear selection" and the print button (safe-area insets), the sheet preview under the list with the cell list collapsible, the diff a full-height sheet with before above after. No zoom on inputs (16 px). The rule editor is a full page with a sticky Save bar that clears the on-screen keyboard (`interactive-widget=resizes-content`, `visualViewport` fallback); condition rows stack (property, operator, value one under the other); decisions are cards.

## 13. Security

### 13.1 Scope `inbox`

- **The linear chain gains a lowest level**: `inbox` ⊂ `read` ⊂ `print` ⊂ `admin` (builder's call B41). `read` implies the inbox capabilities (M15: read-only access may add and select); `inbox` grants nothing of `read`. The enqueue-only key of M8 is a key whose effective scope is `inbox`.
- Today `_validate_api_key` reduces `scopes` to one effective scope from `["admin","print","read"]` and answers `401 key_no_scopes` for any other list (`dependencies.py:332-345`); `AuthContext.scope` is one literal (`:81`). The change is small: `"inbox"` is added to `_SCOPE_HIERARCHY` (`inbox: [inbox]`, `read: [read, inbox]`, and so on up), to the `Scope` literal, to the order list the effective scope is picked from, and `require_inbox = require_scope("inbox")` joins `scope_deps.py`. `AuthContext.scope` stays one literal; an inbox-only key has `scope == "inbox"`. The key form (`AccessKeys.tsx:21`) offers `inbox` as a checkbox with the text "Can add items to the print inbox".
- An `inbox`-only key can call `POST /inbox/items` and nothing else: not `GET /inbox`, not the event stream, not any print route. The enqueue response never returns stored data.
- **An inbox-only key cannot sign in to the browser**: it takes the same `403 scope_too_low` path as the refusal of `read` keys today (`auth_session.py:172-180`, which stays: the browser minimum is `print`). Sessions, their schema and `useSession()` are therefore **unchanged**; no session ever has scope `inbox`. M15 holds at API and scope level and for read-only SSO/bypass sessions; read-key sign-in is a follow-up, not part of this release (kept ruling C15 of the old design).
- `allowed_printer_ids` does not restrict adding (nothing prints); it restricts the inbox print routes as everywhere. The Basic bypass and SSO paths resolve to the scope they have today; since `read` grants `inbox`, a downgraded bypass can add, never print or remove.
- **The Grocy label route keeps ADR 0059**: a `print`-scope key. P3 does not let an `inbox`-only key authenticate there, because that would amend ADR 0059 (builder's call B30); a print-scope key whose rule says "inbox" simply parks.
- The rules API and the call log are `admin`.

### 13.2 No echo, no client-supplied snapshots

Error bodies never contain the request body, an idempotency key, a header value, a token or an upstream address; integration failures keep fixed messages (ADR 0068). Logs name line ids and app names through `log_value`, never titles or keys. A snapshot is only written from a lookup the server made, from `data` the caller added as `manual`, from a webhook payload run through the source's extractor, or from a refresh candidate the server stored. Accept takes ids, never data. Every new route prefix joins the envelope-with-field-paths handler (`error_handlers.py`) and the route-auth guardrail test. Bodies are capped while streaming (256 KiB for inbox routes under the global 2 MiB).

### 13.3 Upstream text is untrusted

Titles, secondary lines, list rows, QR payloads, Grocy names and the call log's payloads come from other systems. They reach the cart list, the cell list, the diff, the notifications, the rule tester, the call log view, the job history and the rendered labels. Rendered as text nodes only (no `dangerouslySetInnerHTML`, no `title`/`aria-label` built from them beyond plain interpolation); never a link target (a line links to the hub's item view by `(app, item_ref)`, encoded; a QR payload is never an `href`); bounded on the way in; not in SSE events or metric labels. Image bytes are served with `nosniff` and a sandbox CSP and never inlined into a page.

### 13.4 Tenancy

One inbox per hub. Every credential that may read sees all lines; `allowed_printer_ids` limits where a credential can print, not which lines it sees, as with sheets (ADR 0053).

### 13.5 Rule safety

Rules cannot execute code or fetch anything; conditions are a closed set of comparisons, no regular expressions (section 7.1). A rule cannot print on a printer or sheet type that does not exist, and nothing in a rule can widen a key's rights: a `print_now` decision still passes `check_printer_access` for the calling key. The tester is admin-only because it reveals configuration.

## 14. Migration

### 14.1 From `localStorage`

On the first load of any page that uses `useCart()`, if `lph.cart` holds lines and `lph.cart.migrated` is absent, the client sends them to `POST /inbox/import` (`read`: M15 lets read-only access add; an `inbox`-only key cannot use it, so the import's softer lookup rule is not open to other apps). It looks each item up for a snapshot and, on lookup failure, stores a name-only snapshot with `snapshot_complete: false` instead of refusing (builder's call B31: the user's cart must not be lost because a source is down). Lines merge by the rule of section 6.2; `origin = ui`. Idempotency: the client makes a random device id once (`lph.device`), and each line's key is `<device id>:<app>:<id>`, so two tabs migrating at once, or a retry after a lost response, import once. After a `2xx` the client writes `lph.cart.migrated` and removes `lph.cart`; on any error it keeps `lph.cart` and tries again on the next load, and the page shows the server inbox plus "N items from this browser could not be moved yet". The `storage`-event sync between tabs is removed; SSE replaces it. The migration code can go after two releases.

### 14.2 Grocy label settings to default plus rules

One Alembic data step, in the migration that creates the rule tables, runs **if** `integrations.grocy.label.enabled` is stored `true` **or** any other `integrations.grocy.label.*` key is stored (builder's call B32):

1. Default row `grocy`: `{target: print_now, printer: <label.printer or null>, sheet_type: <label.sheet_type or null>, layout: {content_type: qr_two_lines}, copies: 1}`.
2. For each label type in the order of `GROCY_LABEL_TYPES`, compute today's effective target (the type's own printer with its own sheet type, else the default's printer and sheet type; the type's content type). If it differs from the default's, create a rule `label_type is <type>` with `source = migration`, the decision carrying the type's own `printer`/`sheet_type` (null when it inherits) and its content type. Types that already behave like the default get no rule.
3. The old keys stay in the settings store, marked deprecated and ignored (they stay registered so a stored value never becomes an unknown key; builder's call B33). The route stops reading them.

Downgrade (ADR 0034): drops the tables; the old keys still hold the pre-upgrade values, so a 1.8.x image prints as before; rule edits made after the upgrade are lost, and the migration's docstring and the release notes say so. Tested on a populated database: before and after, the same Grocy body yields the same printer, sheet type and content type for every label type. An installation that never set Grocy up has no row and gets the parking preset default when it does.

## 15. Testing

Every test that guards a rule has a counter-test against the code without the rule, red for the stated reason (`test-coverage-pflicht`). The full suite runs in CI; locally: lint, types, changed tests, counter-tests. Each mutation path: happy, upstream error, network error. Must-haves, grouped:

- **Inbox**: lookup add stores the snapshot; source down with display data parks incomplete, reference only gives `503` and nothing stored; same key twice is one line; same key, other body `409 idempotency_conflict`; a key reused after printing adds nothing (counter: delete the record on print); identity: same label merges, a different date or code is a new line (counter: merge on `(app, ref, layout)` only); limit counts labels (499 + a 2-copy line is `409`; counter: count lines); expiry warns once and removes with an event and a notice, never silently; `inbox_full`, `selection_too_large`; image line limits (size, pixels, total, wrong bytes with a PNG header, decode bomb), no image route in P3, identity by hash.
- **Scope**: an `inbox` key adds only and cannot read, stream, print, change; a `read` key adds, reads, gets `403` on change/print; an `inbox` key cannot sign in (`403 scope_too_low`; counter: allow it, the session then has an unknown scope); `inbox` is in the hierarchy (counter: leave it out, the key gets `401 key_no_scopes`); the enqueue response has no snapshot field (assert on raw JSON).
- **Rules**: first match wins, AND, order change changes the result; a missing property never matches; unreachable lint; default and inheritance as a unit (a decision naming a printer does not take the default's sheet type; counter: mix them); skip creates nothing; two decisions yield two results; an unregistered layout kind and a non-`printer_default` cut are refused; stale `version` is `409`; the tester equals the receiver (same `extract_properties`; counter: tester with its own extraction) and writes nothing.
- **Grocy route**: the existing tests keep passing unchanged; per label type the migrated default and rules give the **same** printer, sheet type **and** content type as before (golden table comparing printer and content type per label type); inbox decision parks from the payload without calling any plugin (zero calls on the plugin mock) inside the 1.5 s budget; duplicate within 10 s parked once, print-now unchanged; content error never parks; an unusable print-now printer keeps its 503 (counter: turn it into a park); `job_id` still present when something printed; the token never appears in the call log, logs, answers (counter: remove the redaction).
- **Printing**: stale version `409` and nothing queued; printed lines removed, `next_sheet` and `not_printable` stay; `next_sheet` never adds a second placement; two prints of the same lines print once (`409 inbox_item_printing`; counter: no claim); a crash after the queue leaves the line, never loses one; partial sheet print removes only queued copies; a partly placed line keeps its unplaced remainder as `copies` with a bumped `version` (counter: remove the line); the job payload keeps `source_app`; freshness: `snapshot` makes **zero** client calls (assert the call count), fallback prints the snapshot after a call that was made and flags `snapshot_fallback`, `fresh` refuses; lines without a source report `stored`.
- **Refresh**: never writes a snapshot; diff lists only changed fields; accept-all writes exactly the `changed` lines; accept after an edit is `409` and writes nothing (counter: skip the version check); `no_source` is not counted as changed.
- **Call log**: every listed route records, rejected calls too, without a key id; redaction with counter; both caps at write time; an unauthenticated flood evicts nothing authenticated; the final status follows a parked line through to printed.
- **Migrations**: each migration upgrades from the previous head on an empty and a populated database and downgrades; the Grocy data step as above.
- **Frontend** (Vitest + jsdom): selection storage roundtrip, tri-state, Space, pruned ids, SSE arrivals unselected; one preview request for three quick changes; cell and list agree and highlight both ways; migration derives keys, removes `lph.cart` only after `2xx`; read-only session; a title `<img src=x onerror=…>` renders as text in the list, cell list, diff, tester and call log; rule editor: typed operators per property, move buttons reorder, the summary sentence, the tester result; every `localStorage` key (`lph.inbox.selection`, `lph.device`, `lph.cart.migrated`) roundtrips.
- **End to end** (Playwright, fake printers and upstreams): two contexts see each other's adds; a Grocy webhook parked by a rule shows in the inbox with a notification; scan the sheet code, open the sheet page, print the inbox onto it, the line is gone and the cells used; partial print keeps unselected lines after a reload; light and dark screenshots at 1280 and 390 px for cart, preview, diff, rule list, editor and tester (artifacts, not a gate); the editor stays usable with a short viewport (keyboard).

## 16. Order of work, migrations, constraints

One strand (milestone section 5): the package opens with the mockups of section 17 (prepared together with P2 and P6, D25); backend tasks may start before approval, UI tasks wait for it.

| Step | Contents | Migration |
|---|---|---|
| 1 | Scope `inbox` below `read`, key form | none |
| 2 | Inbox store, API, idempotency, limits, `inbox` channel, notices kind | **M-a**: `inbox_items`, `inbox_images`, `inbox_idempotency`, `inbox_state`, `jobs.data_source` |
| 3 | Freshness; tape and sheet print from the inbox; claims | none |
| 4 | Rule engine, tables, API, tester, `RULE_SOURCES` with `grocy` | **M-b**: `integration_print_defaults`, `print_rules`, the Grocy data step (section 14.2) |
| 5 | Grocy route through the rules | none |
| 6 | Webhook call log: the recording middleware outside the body limit, its API | **M-c**: `webhook_calls` |
| 7 | UI: server cart, migration from `localStorage`, selection, sheet preview, scan to sheet | none |
| 8 | UI: rules page, editor, tester, Grocy `labels` tab, call log page | none |
| 9 | Refresh and diff (backend, UI), `inbox.refresh` | **M-d**: `inbox_refreshes` |
| 10 | Notifications, expiry, the "Print inbox" settings section, docs, register rows, release notes | none |

**Delivery** (builder's call B43): P3 ships as **one PR into `milestone/1.9.0`**, like P2, with its tasks reviewed one by one inside it. The inbox API is complete and usable on its own once its tasks (steps 1 to 3) land; the order above stays.

One Alembic chain: M-a to M-d land strictly in this order, never two open at once; each downgrade drops what its upgrade added (the Grocy data step: documented no-op downgrade, section 14.2). `frontend/src/api/schema.gen.ts` is regenerated after every backend API change. The repository is public: English prose, no real hostnames, addresses or personal data in code, docs, tests or fixtures. Security audit at the ship gate; focus: the scope change (step 1), claims (step 3), the Grocy route and call log (steps 5, 6). Docs under `docs/` and the settings help change in the same PRs; the release notes name: the cart moves to the server on first visit; read-only sessions can add and select but not print; the Grocy label settings are now a default plus rules (and where to find them); the legacy webhook routes are unchanged.

## 17. Screens to mock up (maintainer approves before the UI tasks)

Each in light and dark, desktop (1280 px) and phone (390 px) unless noted; English and German strings.

1. **Cart / inbox page with selection**: list of 12 lines mixing UI adds, Grocy webhook lines (badge "from Grocy"), an incomplete line and an image line; header tri-state box, "Clear selection", row toggling, per-line copies and Remove, expiry badges, the print bar "Print 7 of 12 labels", the printer picker, read-only variant without print controls.
2. **Sheet preview from the selection**: page image with cell numbers and the list "Cell → item" with two-way highlight, "Next sheet" and "Not printable here" sections, snapshot markers, the capacity alert, the print bar "Print 9 of 12 labels onto L4736-0012".
3. **Scan to sheet**: the sheet page with the new "Print the inbox onto this sheet (N labels)" action, the resulting `/cart?sheet=` state with the sheet preselected and the preview already built; and the empty-inbox variant of the sheet page.
4. **Refresh and diff**: the summary sentence and line badges after a refresh; the changed-line detail with before/after rendered labels side by side (stacked on phone) and the field diff; Accept / Keep / Accept all / Keep all; the stale-version message; the `snapshot`-mode explanation.
5. **Rule list**: groups per integration, ordered rows with drag handle and up/down buttons, enable switch, summary sentence, badges ("Migrated…", "Never reached"), the "Otherwise" default row, the empty state of an integration without rules.
6. **Rule editor**: conditions with typed operators and value controls, "Print / Do not print", one and two decisions (target, printer, sheet type, layout, copies), the live sentence, validation errors, the phone variant with the keyboard open (Save bar visible).
7. **Rule tester**: the three input modes, a result with matched and unmatched rules, the winner, resolved decisions in words, warnings; the "do not print" result.
8. **Integration default tab** (Grocy `labels`): enable switch, default decision, generated configuration block and key advice, the read-only rule summary with "Edit rules", the last five calls.
9. **Webhook call log**: the table with outcome and final status, a rejected call highlighted, filters, the detail view (payload as text, answer, links to the line or job), the replay confirmation.
10. **Empty, error and expiry states**: empty inbox (and what to do), inbox full (500 labels), a failed refresh, an expired-lines notification and the "labels expire in 3 days" banner, a source unreachable line, a failed claim ("another device is printing these lines").
11. **Notification centre entries** for waiting, expiring and expired lines.
12. **Mobile variants** of 1, 2, 4, 6 (bottom bar, full-height diff sheet, stacked condition rows, keyboard open).

## 18. ADRs needed (written by the maintainer, before the matching merge; milestone design section 4)

| ADR | Supersedes / extends | Covers |
|---|---|---|
| **Server-side print inbox** | supersedes ADR 0046 item 8 (the cart is browser-local); adjusts items 10 and 11 | The inbox as the cart; lines hold label data or an image; one inbox per hub; snapshot and freshness; limits, expiry, idempotency; selection stays per device; removal on acceptance |
| **One rule set for all integrations** | none (replaces decision 2 of the 2026-11-09 inbox design, which was never an ADR) | Integration default plus ordered, AND-conditioned rules, first match wins, one or more decisions or "do not print", tagged layout, defaults for new integrations park, upgrade keeps today's behaviour |

**Proposed additions beyond the milestone table** (the maintainer decides; each changes something an existing ADR or code states): a short ADR **"The scope chain gains `inbox` below `read`"** (extends the hierarchy in `auth/dependencies.py`); and decision-register rows (numbers when merged): the inbox decision, the rule-set decision, `inbox` scope may only add, and "the webhook call log records every webhook call with redaction built in and 14 days / 2000 records". ADR 0059 is **not** touched (section 13.1).

## 19. Builder's calls

| # | Call | Why |
|---|---|---|
| B1 | `source_app` is a validated string, not a DB enum | P4/P5 add sources without a migration |
| B2 | Lines without a lookup source (Grocy label, `manual`, image) are `refreshable: false` and print as stored under every freshness setting, reported `stored`, not a fallback | The built Grocy route has no Grocy API call; a "fresh" Grocy line would add a round trip inside a 1.5 s budget |
| B3 | A merge does not extend `expires_at` | A daily webhook cannot keep a line forever |
| B4 | Lines that become identical after an accept are not merged | An unrequested merge would surprise the selection |
| B5 | Image limits: 1 MiB each, 8 MP, 64 MiB total, PNG/JPEG verified with Pillow, no scaling; PDF rasterised by P5 | The 2 MiB request limit leaves 1 MiB after base64; decode bombs; D23 says check, not scale |
| B6 | No regular expressions in conditions | Caller-chosen text plus a user-written pattern is a denial-of-service risk |
| B7 | At most 4 decisions per outcome | "Two labels per spool" needs two; four is a generous bound |
| B8 | `cut` is in the schema, accepts `printer_default` only in P3, no editor control | D6 is P5's; the field avoids a later migration without shipping a dead control |
| B9 | Rule order is per integration | Rules of different integrations never compete |
| B10 | A catch-all rule marks later rules "never reached" (lint, not an error) | Helps the user without blocking a valid configuration |
| B11 | A `print_now` decision with an unusable printer keeps today's 503 or failed job; it does not fall back to parking | "Update changes nothing" (D1); the old design's fallback was written for an unbuilt route |
| B12 | `GET /inbox` is one answer, no paging | At most 500 lines |
| B13 | At most 50 items per add request | One request's lookups stay inside a caller's timeout |
| B14 | The server resolves data, flags fallbacks and removes printed lines | A client-side build cannot do the last two reliably |
| B15 | `next_sheet` is a leftover list computed by a second plan with the first N items; no second placement | The planner reports `free_cells` in `insufficient_cells`; leftovers wait for the next scanned sheet |
| B16 | Claims are DB columns under `write_transaction`, no lookup or render inside it | Survives a restart; the hub's existing write lock replaces the old in-memory lock |
| B17 | Notification wording "N labels wait in the print inbox", counting lines with `origin != ui` | M9 said "for sheet printing"; D1 lets tape printers park too |
| B18 | Refresh status `no_source` for non-refreshable lines | They cannot change; the summary should not call them unchanged-after-check |
| B19 | The Grocy route's `job_id` becomes nullable and the answer gains `outcome`, `item_ids`, `job_ids` | Parking produces no job; Grocy ignores the body |
| B20 | 10-second duplicate window for parked decisions only | A double click must not double a parked line; print-now behaviour is unchanged |
| B21 | The old optional `?printer=`/`?mode=` URL overrides are not built | ADR 0059 allows no other URL parameter; the rules cover the need |
| B22 | The legacy `/webhook/spoolman` and `/webhook/grocy` routes are unchanged | Rerouting changes what prints; P5's Spoolman stream replaces the former |
| B23 | Call log retention 14 days / 2000 rows, 500 for unauthenticated, 2 KiB for their payloads, enforced at write time | An unauthenticated flood must not fill the table or evict history |
| B24 | A fixed field-name mapping per source in the diff | Human labels without a schema per integration |
| B25 | `inbox.changed` carries counts and ids only | Upstream text stays out of the event log |
| B26 | Roving focus in the list | A long inbox is not 60 tab stops |
| B27 | Default selection: all lines; SSE arrivals unselected | Today the whole cart prints; a webhook must not enter a print already previewed |
| B28 | Scan keeps resolving to the sheet page; the sheet page offers "print the inbox onto this sheet" | The resolver is synchronous; the sheet page already shows the sheet's state |
| B29 | Rules editor and tester live on a central `/settings/rules` page; the integration tab holds the default, setup and a summary | One ordered rule set must be visible and testable as a whole; people still arrive per integration |
| B30 | The Grocy label route stays print-scope (ADR 0059) | Admitting `inbox` keys would amend an accepted ADR |
| B31 | The import stores a name-only snapshot when a lookup fails | The user's cart must not be lost because a source is down |
| B32 | The Grocy data step runs when the webhook is enabled or any label key is stored | Exactly the installations whose behaviour must be kept |
| B33 | The old Grocy label keys stay registered, deprecated and ignored | A stored value must not become an unknown key; downgrade works |
| B34 | The rules API is `admin`; `GET /print-rules` returns the whole page in one answer | Rules expose configuration; one round trip for the editor |
| B35 | A condition on a missing property never matches | "Unknown" must not fall into a rule by accident |
| B36 | Replay of a recorded call is the last and cuttable task | It re-runs a payload through the current rules; useful, not required by M17 |
| B37 | Tabs: Grocy keeps tab id `labels` for the default and setup | D60: tab addresses are a bookmarkable contract |
| B38 | `inbox_expired` notices reuse `internal.notices` and `GET /api/v1/notices` | Removal at expiry cannot be derived in the browser; old images skip unknown kinds |
| B39 | Call recording is one ASGI middleware on the webhook prefixes, outside the body limit; a call refused before its body was read stores only a size class and a header allow-list | Otherwise 413, 401, 415 and 429 would never reach the log; no body is stored for what was never read |
| B40 | A partly placed line stays with `copies` reduced to the remainder and `version` bumped, in the transaction that removes the printed lines; `next_sheet` may show "n of m copies" | The next scan then offers exactly what is left |
| B41 | Scope `inbox` is a new lowest level of the linear chain, not an additive set; read implies it; an inbox-only key cannot sign in | One literal on `AuthContext`; sessions, their schema and `useSession()` stay unchanged |
| B42 | `source_app`, `item_ref`, `data_source` reach tape jobs as internal keyword parameters of `submit_batch_job`/`dispatch_batch` | The public `/batch` schema and `schema.gen.ts` stay unchanged |
| B43 | P3 ships as one PR into the milestone branch, tasks reviewed one by one | Same as P2; the inbox API stands alone after steps 1 to 3 |

## 20. Maintainer approval

2026-12-13: the mockups (P3-1 … P3-11) are approved, including builder's calls B8 and B29. The page "Cart" is renamed "Print inbox" (German "Druck-Eingang") everywhere it is named; the route becomes `/inbox`, and `/cart` (including `/cart?sheet=`) redirects to it so existing links and the sheet page keep working.

## 21. Open questions for the maintainer

None. Every point could be decided from the decisions and the code. The two the maintainer may still want to overrule are builder's calls B8 (no cut control until P5) and B29 (the central rules page).

## 22. Amendments from the implementation pre-flight (2026-12-13)

These builder's calls settle differences between this design and the implementation plan; where they conflict with an earlier section, this section wins.

- **B44 — native image size deferred.** P3 stores image lines but prints no image; `native_size_px` and the size check move to P5 (#410). Section 6.3's "P3 writes `native_size_px`" no longer applies, and sheet printing does not report `image_size_mismatch`.
- **B45 — pixel limit.** The 8 MP limit is checked from the image header before decoding; the process-wide `Pillow.MAX_IMAGE_PIXELS` is left unchanged because other renders share it.
- **B46 — layout on PATCH.** `PATCH /inbox/items/{id}` also accepts `layout` (the line's tagged format, bumps `version`), so the per-line layout select of the cart survives.
- **B47 — settlements on the call record.** A webhook call record keeps a small `settlements` list (line or job id and final state) written when its lines settle, because a line that was printed and then removed can no longer be followed to its job. Section 9.3's "final status is not copied" is replaced by this.
- **B48 — rule engine split.** `load_rule_set(session, integration)` loads; `evaluate(rule_set, properties)` is pure; executing decisions lives in its own module.
- **B49 — ADR.** The server-side print inbox ADR supersedes ADR 0046 as a whole with a new complete ADR (no partial supersession).
- **B50 — call log stores declared fields only.** The stored payload of a webhook call is an allow-list projection of its body onto the fields the route's request schema declares (recursively; the inbox line's `layout` keeps only `kind` and `content_type`); every other key is dropped and only counted (`dropped_fields`, no names). A body that does not parse or validate stores no payload, only size class, content type and the error code. The query keeps only allow-listed parameter names (Grocy label: `token`, always `[redacted]`); other parameters are dropped and counted. Name-based redaction stays as defence in depth on the projected payload. This replaces section 9.3's "redact by field name" as the primary mechanism.
- **B51 — one image per line.** `inbox_images.item_id` is a foreign key with `ON DELETE CASCADE` and carries a unique index, so a line owns at most one image and deleting the line deletes the image. The section 6.3 table lists the column.
- **B52 — remove list bound.** `POST /inbox/remove` takes at most `MAX_REMOVE_REFS = 500` line references, the same bound as the inbox itself (`inbox.max_items` cannot exceed 500); more is `422`.
- **B53 — idempotency callers without a key.** The Pangolin Basic bypass and a bootstrap session have neither a key nor a user; each is one shared credential and so one caller, named by its `auth.source` (`pangolin-bypass`, `bootstrap`). The literal `webhook` of section 6.5 is the legacy webhook secret's, which does not reach the inbox routes.
- **B54 — a change that changes nothing.** `PATCH /inbox/items/{id}` that asks for what the line already is (the same `copies`, the same `layout`) answers `200` with the line unchanged: no `version` bump, no `revision` bump and no `inbox.changed` event. A value that is invalid is still refused.
- **B55 — the connect frame.** The event stream's first `inbox` frame is an `inbox.changed` frame with reason `snapshot` and no item ids; it has the shape of a published change, built by the same function.
- **B56 — the check route's slot errors.** `POST /inbox/check` renders in the caller's render slots like the preview: a request that finds no free slot answers `429` (`too-many-previews`), `503` (`render-unavailable`) or `504` (`render-timeout`) for the whole request; a failing line stays a verdict of its own.
- **B57 — expiry and the summary.** The expiry sweep removes lines, then reads the summary for the `inbox.changed` event inside the same transaction. If that read fails persistently the removal rolls back, so expiry pauses (logged on every sweep) until the read works again; nothing is removed without its event.
