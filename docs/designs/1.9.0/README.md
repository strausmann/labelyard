<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Design mockups for release 1.9.0, parts P2 and P3

Review page for the 1.9.0 mockups. Part P2 (below) is Settings › Integrations; part P3 (from “Part P3” on) is the print inbox and the rule set. The P2 mockups: Settings › Integrations as an overview with one page per integration (#388, #172), Recent jobs with a time (#470) and item-list links to the source app (rest of #243). Each mockup is a static, self-contained HTML page (open it in a browser, or add `?theme=dark` / `?view=<name>`). They use the app's real tokens (copied from `frontend/src/design/tokens.css`, fonts from `@fontsource`). All names, printers and addresses are invented (`*.example.invalid`); times are demo values, "now" being Sat 12 Dec 2026, 14:40. UI copy is English, the app's source language; German comes through the translations.

Screenshots are quantized PNGs (the 390 px ones at 1x) in `png/`, named `<page>[-<view>]-<1280|390>-<light|dark>.png`. Views with a text field also have a `-390x500-light.png` shot that simulates the open on-screen keyboard: the focused field stays in view, the tab bar gives way and the action bar (Test connection, Save) stays above the keyboard.

Rebuild: `cd frontend && pnpm install`, then `node ../docs/designs/1.9.0/src/build.mjs`, `node ../docs/designs/1.9.0/src/shoot.mjs` and `python3 -I ../docs/designs/1.9.0/src/quantize.py`. Check for private data with `sh docs/designs/1.9.0/src/leakcheck.sh` (prints nothing when clean).

## Decisions behind the mockups

- Routes: `/settings/integrations` (overview) and `/settings/integrations/<app>/<tab>`, for example `/settings/integrations/spoolman/connection` and `/settings/integrations/grocy/labels`. The breadcrumb shows the path: Settings › Integrations › Spoolman › Connection.
- An integration shows only tabs that have content now: Snipe-IT Connection; Grocy Connection, Labels; Spoolman Connection, Labels; Paperless Connection. No empty "coming soon" tabs.
- Existing settings move without change in behaviour. One visible change: the Spoolman label fields, folded away on the old long page, are open on their own Labels tab.
- Single-tab pages show no tab bar (P2-4).
- The work page `/integrations/<app>` and the settings page link to each other: "Open Spoolman page" on the settings page, "Settings" (admin only) on the work page (#388).
- Leaving a tab with unsaved edits asks first, inside the page (view `unsaved` in P2-2): Keep editing, Save and leave, Discard changes.
- Phone: the Settings section navigation and the tab bar scroll sideways (`overflow-x: auto`, no wrapping), so more tabs fit later; with the keyboard open the focused field and the action bar stay visible.
- Time format (P2-5), one helper for the Overview and the Jobs list: under a minute `Just now`; under an hour `5 min ago`; today `2 h ago`; yesterday `Yesterday 14:02`; this year `8 Dec, 17:05`; an earlier year adds it, `30 Dec 2025, 16:20`. German view: `vor 5 Min.`, `Gestern 14:02`, `8.12. 17:05`, `30.12.2025 16:20`. The full time is in `title` and `datetime`. The Jobs list today uses `formatTime` in `frontend/src/features/jobs/model.ts` (absolute, short date and time); it would take the same helper so both pages agree.

## P2-1 Integrations overview

Settings › Integrations is now an overview: one tile per integration with its state (Connected, Access denied, Not reachable, Not set up), the time of the last check, whether a public web address is set, and a Settings link. Views: `default` (mixed states), `fresh` (nothing set up), `locked` (one address set by an environment variable). The Clients list moves here unchanged.
[![P2-1 Integrations overview, 1280 px, light](png/p2-01-integrations-overview-1280-light.png)](png/p2-01-integrations-overview-1280-light.png)
Links: [page](./p2-01-integrations-overview.html), [1280 dark](png/p2-01-integrations-overview-1280-dark.png), [390 dark](png/p2-01-integrations-overview-390-dark.png), [390 light](png/p2-01-integrations-overview-390-light.png), [fresh 1280 dark](png/p2-01-integrations-overview-fresh-1280-dark.png), [fresh 1280 light](png/p2-01-integrations-overview-fresh-1280-light.png), [fresh 390 dark](png/p2-01-integrations-overview-fresh-390-dark.png), [fresh 390 light](png/p2-01-integrations-overview-fresh-390-light.png), [locked 1280 dark](png/p2-01-integrations-overview-locked-1280-dark.png), [locked 1280 light](png/p2-01-integrations-overview-locked-1280-light.png), [locked 390 dark](png/p2-01-integrations-overview-locked-390-dark.png), [locked 390 light](png/p2-01-integrations-overview-locked-390-light.png)

## P2-2 Spoolman page

One page with the tabs Connection and Labels (route per tab, breadcrumb, link to the work page "Open Spoolman page"). New authentication choice (#172): None, Basic auth (username, sealed password) or Key header (free header name, sealed value). The connection test says Connected, Access denied — check username/password or key, or Not reachable, with the time of the check. Views: `connection`, `header`, `denied`, `unreachable`, `labels` (the moved label fields), `locked` (API URL set by an environment variable), `unsaved` (in-page confirm when leaving a tab with edits).
[![P2-2 Spoolman page, 1280 px, light](png/p2-02-spoolman-connection-1280-light.png)](png/p2-02-spoolman-connection-1280-light.png)
Links: [page](./p2-02-spoolman.html), [connection 1280 dark](png/p2-02-spoolman-connection-1280-dark.png), [connection 390 dark](png/p2-02-spoolman-connection-390-dark.png), [connection 390 light](png/p2-02-spoolman-connection-390-light.png), [connection 390x500 light](png/p2-02-spoolman-connection-390x500-light.png), [denied 1280 dark](png/p2-02-spoolman-denied-1280-dark.png), [denied 1280 light](png/p2-02-spoolman-denied-1280-light.png), [denied 390 dark](png/p2-02-spoolman-denied-390-dark.png), [denied 390 light](png/p2-02-spoolman-denied-390-light.png), [denied 390x500 light](png/p2-02-spoolman-denied-390x500-light.png), [header 1280 dark](png/p2-02-spoolman-header-1280-dark.png), [header 1280 light](png/p2-02-spoolman-header-1280-light.png), [header 390 dark](png/p2-02-spoolman-header-390-dark.png), [header 390 light](png/p2-02-spoolman-header-390-light.png), [header 390x500 light](png/p2-02-spoolman-header-390x500-light.png), [labels 1280 dark](png/p2-02-spoolman-labels-1280-dark.png), [labels 1280 light](png/p2-02-spoolman-labels-1280-light.png), [labels 390 dark](png/p2-02-spoolman-labels-390-dark.png), [labels 390 light](png/p2-02-spoolman-labels-390-light.png), [labels 390x500 light](png/p2-02-spoolman-labels-390x500-light.png), [locked 1280 dark](png/p2-02-spoolman-locked-1280-dark.png), [locked 1280 light](png/p2-02-spoolman-locked-1280-light.png), [locked 390 dark](png/p2-02-spoolman-locked-390-dark.png), [locked 390 light](png/p2-02-spoolman-locked-390-light.png), [locked 390x500 light](png/p2-02-spoolman-locked-390x500-light.png), [unreachable 1280 dark](png/p2-02-spoolman-unreachable-1280-dark.png), [unreachable 1280 light](png/p2-02-spoolman-unreachable-1280-light.png), [unreachable 390 dark](png/p2-02-spoolman-unreachable-390-dark.png), [unreachable 390 light](png/p2-02-spoolman-unreachable-390-light.png), [unreachable 390x500 light](png/p2-02-spoolman-unreachable-390x500-light.png), [unsaved 1280 dark](png/p2-02-spoolman-unsaved-1280-dark.png), [unsaved 1280 light](png/p2-02-spoolman-unsaved-1280-light.png), [unsaved 390 dark](png/p2-02-spoolman-unsaved-390-dark.png), [unsaved 390 light](png/p2-02-spoolman-unsaved-390-light.png)

## P2-3 Grocy page

Tabs Connection and Labels; Labels is the existing Grocy label settings and the config.php lines, moved unchanged.
[![P2-3 Grocy page, 1280 px, light](png/p2-03-grocy-connection-1280-light.png)](png/p2-03-grocy-connection-1280-light.png)
Links: [page](./p2-03-grocy.html), [connection 1280 dark](png/p2-03-grocy-connection-1280-dark.png), [connection 390 dark](png/p2-03-grocy-connection-390-dark.png), [connection 390 light](png/p2-03-grocy-connection-390-light.png), [connection 390x500 light](png/p2-03-grocy-connection-390x500-light.png), [labels 1280 dark](png/p2-03-grocy-labels-1280-dark.png), [labels 1280 light](png/p2-03-grocy-labels-1280-light.png), [labels 390 dark](png/p2-03-grocy-labels-390-dark.png), [labels 390 light](png/p2-03-grocy-labels-390-light.png)

## P2-4 Snipe-IT page (one tab)

A page with a single tab. Decision: no tab bar is shown (a lone tab does nothing and hints at tabs that do not exist); the breadcrumb still ends in Connection and the route keeps `/connection`, so every integration has the same addresses and adding a tab later breaks no link. Paperless looks the same.
[![P2-4 Snipe-IT page (one tab), 1280 px, light](png/p2-04-snipeit-connection-1280-light.png)](png/p2-04-snipeit-connection-1280-light.png)
Links: [page](./p2-04-snipeit.html), [connection 1280 dark](png/p2-04-snipeit-connection-1280-dark.png), [connection 390 dark](png/p2-04-snipeit-connection-390-dark.png), [connection 390 light](png/p2-04-snipeit-connection-390-light.png), [connection 390x500 light](png/p2-04-snipeit-connection-390x500-light.png)

## P2-5 Recent jobs with time (#470)

Overview, Recent jobs: each row shows when the job was made next to the printer. View `hover` draws the full time that the browser tooltip shows.
[![P2-5 Recent jobs with time (#470), 1280 px, light](png/p2-05-recent-jobs-time-1280-light.png)](png/p2-05-recent-jobs-time-1280-light.png)
Links: [page](./p2-05-recent-jobs-time.html), [1280 dark](png/p2-05-recent-jobs-time-1280-dark.png), [390 dark](png/p2-05-recent-jobs-time-390-dark.png), [390 light](png/p2-05-recent-jobs-time-390-light.png), [hover 1280 dark](png/p2-05-recent-jobs-time-hover-1280-dark.png), [hover 1280 light](png/p2-05-recent-jobs-time-hover-1280-light.png), [hover 390 dark](png/p2-05-recent-jobs-time-hover-390-dark.png), [hover 390 light](png/p2-05-recent-jobs-time-hover-390-light.png)

## P2-6 Item list: Open in the source app (#243)

Item rows on an integration's work page get an external-link button that opens the item in Grocy, Snipe-IT or Spoolman in a new tab. No public web address, no link (view `no-address`, with a hint for admins). View `spools`: Spoolman rows with swatches and a long name. The page also links to the integration's settings (#388).
[![P2-6 Item list: Open in the source app (#243), 1280 px, light](png/p2-06-item-list-links-1280-light.png)](png/p2-06-item-list-links-1280-light.png)
Links: [page](./p2-06-item-list-links.html), [1280 dark](png/p2-06-item-list-links-1280-dark.png), [390 dark](png/p2-06-item-list-links-390-dark.png), [390 light](png/p2-06-item-list-links-390-light.png), [390x500 light](png/p2-06-item-list-links-390x500-light.png), [no address 1280 dark](png/p2-06-item-list-links-no-address-1280-dark.png), [no address 1280 light](png/p2-06-item-list-links-no-address-1280-light.png), [no address 390 dark](png/p2-06-item-list-links-no-address-390-dark.png), [no address 390 light](png/p2-06-item-list-links-no-address-390-light.png), [no address 390x500 light](png/p2-06-item-list-links-no-address-390x500-light.png), [spools 1280 dark](png/p2-06-item-list-links-spools-1280-dark.png), [spools 1280 light](png/p2-06-item-list-links-spools-1280-light.png), [spools 390 dark](png/p2-06-item-list-links-spools-390-dark.png), [spools 390 light](png/p2-06-item-list-links-spools-390-light.png), [spools 390x500 light](png/p2-06-item-list-links-spools-390x500-light.png)

## Part P3: print inbox and rule set (#27)

Mockups for 1.9.0 package P3, from the design [`2026-12-13-p3-print-inbox-design.md`](../../superpowers/specs/2026-12-13-p3-print-inbox-design.md) section 17: the server-side cart with selection, the sheet preview from the selection, scan to sheet, refresh and diff, the rule list, editor and tester, the Grocy default tab, the webhook call log, empty/error/expiry states and the notification entries. They need the maintainer's approval before any P3 UI code is written. Same files, tokens and pipeline as P2; all names, printers, items and addresses are invented (`*.example.invalid`, documentation address ranges), and "now" is Sun 13 Dec 2026, 11:30. UI copy is English; the German view is on P3-1.

Screenshots: `png/p3-NN-<name>[-<view>]-<1280|390>-<light|dark>.png`, plus `-390x500-light.png` (on-screen keyboard open) for every view with a text field. Rebuild with the same three commands as above (`build.mjs p3`, `shoot.mjs p3`, `quantize.py`), then `leakcheck.sh`.

## Decisions behind the P3 mockups

- Mocked as the spec says; where a choice was open it is listed in "Questions for the maintainer" below.
- Cart page: list left, Print panel right (one column below 1280 px), as today. On a phone the printer comes first and a sticky bottom bar holds the selection count, "Clear selection" and the print button; the bar and the panel never both show.
- Selection is per device. The twelve example lines carry one copy each so "Print 7 of 12 labels" reads literally (copies are counted in labels). The sheet pages use a selection where one line has four copies, so that a partly placed line ("1 of 4 copies") can be shown: 9 lines, 12 labels, 9 placed, 2 on the next sheet, 1 not printable.
- Rules live on one central page, `/settings/rules` (groups per integration, because order matters and the first match wins); the integration's Labels tab keeps the default, setup and a read-only summary. The settings navigation gains "Print rules" and "Webhook log". P3 registers only Grocy: the Kept group (preset rules) and Fridge Assistant (no rules) are drawn to check the layout and arrive with P5.
- No cut control anywhere (P5). No image can be printed yet: an image line is listed, thumbnailed and not selectable.
- Phone: condition rows stack, decisions are cards, the diff is a full-height sheet with before above after, the cell list collapses to three rows; the Save bar and the print bar stay above the keyboard.
- "Print N of M labels" counts only the device's selection everywhere, the sheet page action included.
- The Settings navigation keeps the two new sections "Print rules" and "Webhook log" (maintainer decision), eight in all.
- Not mocked: the "Print inbox" section of Settings (limits, expiry, freshness), because section 17 does not list it; and the key form checkbox for the `inbox` scope.

## Maintainer approval (2026-12-13)

The P3 mockups are approved. The page is renamed: "Cart" becomes "Print inbox" (German "Druck-Eingang") in the page title, navigation, the header icon's label and the notifications; the route `/cart` stays and gains `/inbox` as its name, with `/cart` redirecting. The screenshots still show the old title.

## P3-1 Cart / print inbox with selection

The server-side cart. 12 lines from the UI, from Grocy (badge “from Grocy”), an incomplete line and an image line; tri-state header box, “Clear selection”, whole-row toggle, copies and Remove per line, expiry badges, the button “Print 7 of 12 labels”, the printer picker. Views: `default`, `readonly` (no print button, copies or Remove), `german` (text length), `copies` (a copies field has focus, keyboard open).
[![P3-1 Cart / print inbox with selection, 1280 px, light](png/p3-01-cart-inbox-1280-light.png)](png/p3-01-cart-inbox-1280-light.png)
Links: [page](./p3-01-cart-inbox.html), [1280 dark](png/p3-01-cart-inbox-1280-dark.png), [390 dark](png/p3-01-cart-inbox-390-dark.png), [390 light](png/p3-01-cart-inbox-390-light.png), [copies 1280 dark](png/p3-01-cart-inbox-copies-1280-dark.png), [copies 1280 light](png/p3-01-cart-inbox-copies-1280-light.png), [copies 390 dark](png/p3-01-cart-inbox-copies-390-dark.png), [copies 390 light](png/p3-01-cart-inbox-copies-390-light.png), [copies 390x500 light](png/p3-01-cart-inbox-copies-390x500-light.png), [german 1280 dark](png/p3-01-cart-inbox-german-1280-dark.png), [german 1280 light](png/p3-01-cart-inbox-german-1280-light.png), [german 390 dark](png/p3-01-cart-inbox-german-390-dark.png), [german 390 light](png/p3-01-cart-inbox-german-390-light.png), [readonly 1280 dark](png/p3-01-cart-inbox-readonly-1280-dark.png), [readonly 1280 light](png/p3-01-cart-inbox-readonly-1280-light.png), [readonly 390 dark](png/p3-01-cart-inbox-readonly-390-dark.png), [readonly 390 light](png/p3-01-cart-inbox-readonly-390-light.png)

## P3-2 Sheet preview from the selection

A page printer is chosen: the sheet picture with cell numbers beside the list “Cell → item”, two-way highlight (view `highlight`), “Next sheet” with a partly placed line (“1 of 4 copies”), “Not printable here”, “snapshot” markers, the capacity alert and “Print 9 of 12 labels onto L4736-0012”. This page uses a selection where one line has four copies (9 lines, 12 labels).
[![P3-2 Sheet preview from the selection, 1280 px, light](png/p3-02-sheet-preview-1280-light.png)](png/p3-02-sheet-preview-1280-light.png)
Links: [page](./p3-02-sheet-preview.html), [1280 dark](png/p3-02-sheet-preview-1280-dark.png), [390 dark](png/p3-02-sheet-preview-390-dark.png), [390 light](png/p3-02-sheet-preview-390-light.png), [highlight 1280 dark](png/p3-02-sheet-preview-highlight-1280-dark.png), [highlight 1280 light](png/p3-02-sheet-preview-highlight-1280-light.png), [highlight 390 dark](png/p3-02-sheet-preview-highlight-390-dark.png), [highlight 390 light](png/p3-02-sheet-preview-highlight-390-light.png)

## P3-3 Scan to sheet

The sheet page with the new action “Print 12 labels onto this sheet” (the device's selection) (view `sheet`), the empty-inbox variant (`sheet-empty`), and the cart state it leads to with the sheet preselected and the preview already built (`cart`).
[![P3-3 Scan to sheet, 1280 px, light](png/p3-03-scan-to-sheet-sheet-1280-light.png)](png/p3-03-scan-to-sheet-sheet-1280-light.png)
Links: [page](./p3-03-scan-to-sheet.html), [cart 1280 dark](png/p3-03-scan-to-sheet-cart-1280-dark.png), [cart 1280 light](png/p3-03-scan-to-sheet-cart-1280-light.png), [cart 390 dark](png/p3-03-scan-to-sheet-cart-390-dark.png), [cart 390 light](png/p3-03-scan-to-sheet-cart-390-light.png), [sheet 1280 dark](png/p3-03-scan-to-sheet-sheet-1280-dark.png), [sheet 390 dark](png/p3-03-scan-to-sheet-sheet-390-dark.png), [sheet 390 light](png/p3-03-scan-to-sheet-sheet-390-light.png), [sheet-empty 1280 dark](png/p3-03-scan-to-sheet-sheet-empty-1280-dark.png), [sheet-empty 1280 light](png/p3-03-scan-to-sheet-sheet-empty-1280-light.png), [sheet-empty 390 dark](png/p3-03-scan-to-sheet-sheet-empty-390-dark.png), [sheet-empty 390 light](png/p3-03-scan-to-sheet-sheet-empty-390-light.png)

## P3-4 Refresh and diff

After “Refresh data”: the summary sentence and line badges (`summary`), the changed-line detail with before/after rendered labels side by side (stacked on a phone) and the field diff, Accept / Keep, Accept all, Keep all (`detail`), the stale-version message (`stale`), and the explanation for the “stored data only” mode (`snapshot`).
[![P3-4 Refresh and diff, 1280 px, light](png/p3-04-refresh-diff-summary-1280-light.png)](png/p3-04-refresh-diff-summary-1280-light.png)
Links: [page](./p3-04-refresh-diff.html), [detail 1280 dark](png/p3-04-refresh-diff-detail-1280-dark.png), [detail 1280 light](png/p3-04-refresh-diff-detail-1280-light.png), [detail 390 dark](png/p3-04-refresh-diff-detail-390-dark.png), [detail 390 light](png/p3-04-refresh-diff-detail-390-light.png), [snapshot 1280 dark](png/p3-04-refresh-diff-snapshot-1280-dark.png), [snapshot 1280 light](png/p3-04-refresh-diff-snapshot-1280-light.png), [snapshot 390 dark](png/p3-04-refresh-diff-snapshot-390-dark.png), [snapshot 390 light](png/p3-04-refresh-diff-snapshot-390-light.png), [stale 1280 dark](png/p3-04-refresh-diff-stale-1280-dark.png), [stale 1280 light](png/p3-04-refresh-diff-stale-1280-light.png), [stale 390 dark](png/p3-04-refresh-diff-stale-390-dark.png), [stale 390 light](png/p3-04-refresh-diff-stale-390-light.png), [summary 1280 dark](png/p3-04-refresh-diff-summary-1280-dark.png), [summary 390 dark](png/p3-04-refresh-diff-summary-390-dark.png), [summary 390 light](png/p3-04-refresh-diff-summary-390-light.png)

## P3-5 Rule list

`/settings/rules`: groups per integration, ordered rows with drag handle and up/down buttons, enable switch, summary sentence, badges (“Migrated…”, “Preset”, “Never reached”, “Do not print”), the “Otherwise” default row, and the empty state of an integration without rules. View `drag` shows a row being moved.
[![P3-5 Rule list, 1280 px, light](png/p3-05-rule-list-1280-light.png)](png/p3-05-rule-list-1280-light.png)
Links: [page](./p3-05-rule-list.html), [1280 dark](png/p3-05-rule-list-1280-dark.png), [390 dark](png/p3-05-rule-list-390-dark.png), [390 light](png/p3-05-rule-list-390-light.png), [drag 1280 dark](png/p3-05-rule-list-drag-1280-dark.png), [drag 1280 light](png/p3-05-rule-list-drag-1280-light.png), [drag 390 dark](png/p3-05-rule-list-drag-390-dark.png), [drag 390 light](png/p3-05-rule-list-drag-390-light.png)

## P3-6 Rule editor

A real page: AND conditions with typed operators and value controls, “Print” / “Do not print”, one decision (`one`, keyboard open on a phone), two decisions (`two`), “Do not print” (`skip`) and validation errors with Save disabled and its reason (`errors`, keyboard open), plus the live sentence.
[![P3-6 Rule editor, 1280 px, light](png/p3-06-rule-editor-one-1280-light.png)](png/p3-06-rule-editor-one-1280-light.png)
Links: [page](./p3-06-rule-editor.html), [errors 1280 dark](png/p3-06-rule-editor-errors-1280-dark.png), [errors 1280 light](png/p3-06-rule-editor-errors-1280-light.png), [errors 390 dark](png/p3-06-rule-editor-errors-390-dark.png), [errors 390 light](png/p3-06-rule-editor-errors-390-light.png), [errors 390x500 light](png/p3-06-rule-editor-errors-390x500-light.png), [one 1280 dark](png/p3-06-rule-editor-one-1280-dark.png), [one 390 dark](png/p3-06-rule-editor-one-390-dark.png), [one 390 light](png/p3-06-rule-editor-one-390-light.png), [one 390x500 light](png/p3-06-rule-editor-one-390x500-light.png), [skip 1280 dark](png/p3-06-rule-editor-skip-1280-dark.png), [skip 1280 light](png/p3-06-rule-editor-skip-1280-light.png), [skip 390 dark](png/p3-06-rule-editor-skip-390-dark.png), [skip 390 light](png/p3-06-rule-editor-skip-390-light.png), [two 1280 dark](png/p3-06-rule-editor-two-1280-dark.png), [two 1280 light](png/p3-06-rule-editor-two-1280-light.png), [two 390 dark](png/p3-06-rule-editor-two-390-dark.png), [two 390 light](png/p3-06-rule-editor-two-390-light.png)

## P3-7 Rule tester

Three input modes: sample values (`sample`), paste payload (`paste`) and from the call log (`log`). The result lists what the hub read, every rule with its match or first failing condition, the winner, what would happen in words and warnings. View `skip` shows the “do not print” result. Prints and stores nothing.
[![P3-7 Rule tester, 1280 px, light](png/p3-07-rule-tester-sample-1280-light.png)](png/p3-07-rule-tester-sample-1280-light.png)
Links: [page](./p3-07-rule-tester.html), [log 1280 dark](png/p3-07-rule-tester-log-1280-dark.png), [log 1280 light](png/p3-07-rule-tester-log-1280-light.png), [log 390 dark](png/p3-07-rule-tester-log-390-dark.png), [log 390 light](png/p3-07-rule-tester-log-390-light.png), [paste 1280 dark](png/p3-07-rule-tester-paste-1280-dark.png), [paste 1280 light](png/p3-07-rule-tester-paste-1280-light.png), [paste 390 dark](png/p3-07-rule-tester-paste-390-dark.png), [paste 390 light](png/p3-07-rule-tester-paste-390-light.png), [paste 390x500 light](png/p3-07-rule-tester-paste-390x500-light.png), [sample 1280 dark](png/p3-07-rule-tester-sample-1280-dark.png), [sample 390 dark](png/p3-07-rule-tester-sample-390-dark.png), [sample 390 light](png/p3-07-rule-tester-sample-390-light.png), [sample 390x500 light](png/p3-07-rule-tester-sample-390x500-light.png), [skip 1280 dark](png/p3-07-rule-tester-skip-1280-dark.png), [skip 1280 light](png/p3-07-rule-tester-skip-1280-light.png), [skip 390 dark](png/p3-07-rule-tester-skip-390-dark.png), [skip 390 light](png/p3-07-rule-tester-skip-390-light.png)

## P3-8 Integration default tab (Grocy Labels)

The Labels tab keeps the switch and the config.php lines with key advice, and gains the default decision, a read-only summary of the Grocy rules with “Edit rules”, a note that the old settings were moved, and the last calls. View `page` shows the default on a page printer (sheet type field).
[![P3-8 Integration default tab (Grocy Labels), 1280 px, light](png/p3-08-grocy-labels-default-1280-light.png)](png/p3-08-grocy-labels-default-1280-light.png)
Links: [page](./p3-08-grocy-labels-default.html), [1280 dark](png/p3-08-grocy-labels-default-1280-dark.png), [390 dark](png/p3-08-grocy-labels-default-390-dark.png), [390 light](png/p3-08-grocy-labels-default-390-light.png), [page 1280 dark](png/p3-08-grocy-labels-default-page-1280-dark.png), [page 1280 light](png/p3-08-grocy-labels-default-page-1280-light.png), [page 390 dark](png/p3-08-grocy-labels-default-page-390-dark.png), [page 390 light](png/p3-08-grocy-labels-default-page-390-light.png)

## P3-9 Webhook call log

`/settings/webhook-log` (admin): the table with outcome and the live final status, a rejected call highlighted, filters (`list`); the detail with payload as text, the answer and links to the job and sheet (`detail`); a refused call with “Replay this call” (`failed`) and the replay confirmation (`replay`).
[![P3-9 Webhook call log, 1280 px, light](png/p3-09-webhook-log-list-1280-light.png)](png/p3-09-webhook-log-list-1280-light.png)
Links: [page](./p3-09-webhook-log.html), [detail 1280 dark](png/p3-09-webhook-log-detail-1280-dark.png), [detail 1280 light](png/p3-09-webhook-log-detail-1280-light.png), [detail 390 dark](png/p3-09-webhook-log-detail-390-dark.png), [detail 390 light](png/p3-09-webhook-log-detail-390-light.png), [failed 1280 dark](png/p3-09-webhook-log-failed-1280-dark.png), [failed 1280 light](png/p3-09-webhook-log-failed-1280-light.png), [failed 390 dark](png/p3-09-webhook-log-failed-390-dark.png), [failed 390 light](png/p3-09-webhook-log-failed-390-light.png), [list 1280 dark](png/p3-09-webhook-log-list-1280-dark.png), [list 390 dark](png/p3-09-webhook-log-list-390-dark.png), [list 390 light](png/p3-09-webhook-log-list-390-light.png), [replay 1280 dark](png/p3-09-webhook-log-replay-1280-dark.png), [replay 1280 light](png/p3-09-webhook-log-replay-1280-light.png), [replay 390 dark](png/p3-09-webhook-log-replay-390-dark.png), [replay 390 light](png/p3-09-webhook-log-replay-390-light.png)

## P3-10 Empty, error and expiry states

Views: `empty` (what to do), `full` (500 labels), `refresh-failed`, `expiring` (3-day warning and the “expired and were removed” note), `unreachable` (lines print from stored data), `claim` (“another device is printing these lines”).
[![P3-10 Empty, error and expiry states, 1280 px, light](png/p3-10-states-empty-1280-light.png)](png/p3-10-states-empty-1280-light.png)
Links: [page](./p3-10-states.html), [claim 1280 dark](png/p3-10-states-claim-1280-dark.png), [claim 1280 light](png/p3-10-states-claim-1280-light.png), [claim 390 dark](png/p3-10-states-claim-390-dark.png), [claim 390 light](png/p3-10-states-claim-390-light.png), [empty 1280 dark](png/p3-10-states-empty-1280-dark.png), [empty 390 dark](png/p3-10-states-empty-390-dark.png), [empty 390 light](png/p3-10-states-empty-390-light.png), [expiring 1280 dark](png/p3-10-states-expiring-1280-dark.png), [expiring 1280 light](png/p3-10-states-expiring-1280-light.png), [expiring 390 dark](png/p3-10-states-expiring-390-dark.png), [expiring 390 light](png/p3-10-states-expiring-390-light.png), [full 1280 dark](png/p3-10-states-full-1280-dark.png), [full 1280 light](png/p3-10-states-full-1280-light.png), [full 390 dark](png/p3-10-states-full-390-dark.png), [full 390 light](png/p3-10-states-full-390-light.png), [refresh-failed 1280 dark](png/p3-10-states-refresh-failed-1280-dark.png), [refresh-failed 1280 light](png/p3-10-states-refresh-failed-1280-light.png), [refresh-failed 390 dark](png/p3-10-states-refresh-failed-390-dark.png), [refresh-failed 390 light](png/p3-10-states-refresh-failed-390-light.png), [unreachable 1280 dark](png/p3-10-states-unreachable-1280-dark.png), [unreachable 1280 light](png/p3-10-states-unreachable-1280-light.png), [unreachable 390 dark](png/p3-10-states-unreachable-390-dark.png), [unreachable 390 light](png/p3-10-states-unreachable-390-light.png)

## P3-11 Notification centre entries

The centre with the three new entries: “N labels wait in the print inbox”, “N labels expire in 3 days or less” and “N labels expired and were removed”, next to an existing printer entry; a full-height sheet on a phone.
[![P3-11 Notification centre entries, 1280 px, light](png/p3-11-notifications-1280-light.png)](png/p3-11-notifications-1280-light.png)
Links: [page](./p3-11-notifications.html), [1280 dark](png/p3-11-notifications-1280-dark.png), [390 dark](png/p3-11-notifications-390-dark.png), [390 light](png/p3-11-notifications-390-light.png)

## Part P4: integration layer (#28, #244, #242, #236, #343, #173, #151)

Mockups for the integration layer of 1.9.0: free-text search in one integration and across all of them, the item page with details and the hub image proxy, the per-integration switch for person names (D10), the Snipe-IT location scan, the Kept labels and the Paperless ASN label job. Same format as P2 and P3 (static pages, `?theme=dark`, `?view=<name>`, real tokens). Everything is demo data; pictures are drawn demo images. Mockups are for approval before any UI code is written (D25). Build with `node ../docs/designs/1.9.0/src/build.mjs p4`, `shoot.mjs p4` and `quantize.py`.

| Page | Views | What it shows |
|---|---|---|
| [P4-1 Search in one integration](./p4-01-search-one.html) | `results` (phone with keyboard open too), `loading`, `none`, `error`, `start`, `german` | Field “Search or enter an ID”, hits with thumbnail, kind, decision line, status and location (#242, #28) |
| [P4-2 Search across all integrations](./p4-02-search-all.html) | `results`, `exact`, `partial`, `loading`, `none`, `down` | Grouped results per integration with counts, exact match first, an unreachable integration as a calm notice (#343) |
| [P4-3 Item page with details](./p4-03-item-details.html) | `hidden`, `shown`, `noimage`, `imgerror` | Image through the proxy, details list, person field hidden by default (D10), print controls first on a phone (#244) |
| [P4-4 Show person names](./p4-04-person-names-switch.html) | `off`, `on` | The switch in Settings › Integrations › Snipe-IT, off by default (D10) |
| [P4-5 Snipe-IT location scan](./p4-05-snipeit-location.html) | `default`, `sublocations`, `several`, `notfound`, `down` | Assets at a location, sub-locations, print from the list, honest not-found messages (#236) |
| [P4-6 Kept label](./p4-06-kept-label.html) | `container`, `place`, `thing` | The agreed container label (62 mm, QR plus three lines, two copies) at true proportions; places and things as proposals (#173) |
| [P4-7a Paperless ASN job](./p4-07a-asn-job.html) | `new-partly` (keyboard shot), `new-complete`, `use-up`, `continue`, `down` | Sheet type L4731REV, new or started sheet, fill gaps or continue, number preview, IPP print (#151) |
| [P4-7b ASN numbers](./p4-07b-asn-numbers.html) | `overview`, `release`, `down` | Assigned, printed-not-scanned and free sets, stale list with Mark lost and Release, release confirmation (#151) |
| [P4-7c ASN label](./p4-07c-asn-label.html) | `new-sheet`, `started-sheet` | One label at 25.4 × 10 mm proportions, true size, 7 × 27 sheet map with used and free cells (#151) |
| [P4-7d ASN series and connections](./p4-07d-asn-series.html) | `picker`, `settings`, `editor` | **Added after operator decision 2026-12-15, needs its own approval.** Series picker in the ASN job (connection, range, next free number), Paperless connections with their series, overlap and marker validation (#151) |

Screenshots: `png/p4-*` in the naming of P2 and P3 (`-1280|390-light|dark`, views with a keyboard shot also `-390x500-light`).

Open points for the builder (also in the notes of each page): whether Kept's “labelPrinted” flag is set by the hub (#173); a bulk “Mark selected lost” for stale ASN numbers (not in #151, not drawn); the 0 mm vertical gap of L4731REV (calibration sheet settles it).

## Part P5a: Kept label webhook (#489)

Mockups for 1.9.0 package P5a, from the design [`2026-12-15-p5a-kept-webhook-design.md`](../../superpowers/specs/2026-12-15-p5a-kept-webhook-design.md) section 14: the Kept settings tab "Label webhook", the secret dialog and the rule editor and tester with the Kept source. Same format as P2 to P4 (static pages, `?theme=dark`, `?view=<name>`, real tokens). "Now" is Tue 15 Dec 2026, 15:12. Everything is demo data: hosts are `*.example.invalid`, the "secret" is built from obviously invented words (the real one comes from `crypto.getRandomValues` in the browser). Mockups are for approval before any UI code is written (D25). Build with `node ../docs/designs/1.9.0/src/build.mjs p5a`, `shoot.mjs p5a` and `quantize.py`; then `leakcheck.sh`.

| Page | Views | What it shows |
|---|---|---|
| [P5a-1 Kept settings, Label webhook](./p5a-01-kept-webhook-tab.html) | `none`, `ok`, `rotated`, `german` | Not set up (switch disabled until a secret exists, address with Copy, "Generate and set secret", the setup reminders, examples instead of preset rules); enabled and healthy (last delivery, last test, fingerprint, rules summary, last calls incl. a refused one); secret rotated with the previous secret valid and a 60-minute countdown; German for text length |
| [P5a-2 Secret dialog](./p5a-02-kept-webhook-secret-dialog.html) | `generate`, `copied`, `copy-failed`, `rotate-confirm`, `rotate-shown`, `error` | Secret shown once after it is saved, Copy, "I copied the secret" gating Done; clipboard refused on plain http; rotate confirmation with the 60-minute overlap; failed save shows no secret |
| [P5a-3a Rule editor with Kept](./p5a-03a-kept-rule-editor.html) | `editor` (keyboard shot), `properties` | The seven Kept properties, the four layouts, Copies replaced by a read-only "As chosen in Kept" box |
| [P5a-3b Rule tester with Kept](./p5a-03b-kept-rule-tester.html) | `sample` (keyboard shot), `paste` (keyboard shot), `log` | Kept sample picker, pasted body, recorded test webhooks; result with rules in order and the label the winning decision would print, drawn at true proportions |

Screenshots: `png/p5a-*` in the naming of P2 to P4 (`-1280|390-light|dark`, views with a keyboard shot also `-390x500-light`). The secret dialog and the settings tab have no focused text field, so they have no keyboard shot; on a phone the dialog is a bottom sheet with its footer in view.

Open points for the maintainer (also in the notes of each page):

- Copies: the rule editor and the default block show a read-only "As chosen in Kept" box (spec B2, question Q1). If rules should be able to demand "at least N", the box becomes a field.
- "Name on the label" in the tester's sample form is not a rule property; it exists only so the preview can be drawn (B16).
- The spec names the confirm button "I have pasted it into Kept"; the dialog uses the tick "I copied the secret" and "Done", because Labelyard cannot know what was pasted. Close without copying is allowed (the secret is already saved; rotating gives a new one).
- Not drawn: a confirmation for "Remove secret" (it also switches the webhook off), an "Add this rule" button on the three example rules, a field to paste your own secret.

## Part P5b: Kept label layouts (#489, #173)

[Mockup page](./p5b-01-kept-label-layouts.html) (views `overview`, `ql62`, `ql29`, `tape`, `sheets`, `stacked`): Kept labels for QL 62 and 29 mm rolls, P-touch tape from 24 to 6 mm and sheet cells, in two directions: (a) Kept's own arrangement (QR left, code bold, name, small path) and (b) own designs (headline, name first, tower, kind bar). Every variant draws a thing, a container and a place to scale (4 px per mm; tapes 8 px per mm), says what needs building (a new line map only, a new layout, a new medium) and checks the QR module size and the smallest text against `docs/learnings/print-feasibility.md`. Impossible combinations (full-address QR on 6 and 3.5 mm tape) are listed with the reason. Light page only; screenshots are taken at 2x (`png/p5b-*`). Build with `node ../docs/designs/1.9.0/src/build.mjs p5b`, `shoot.mjs p5b` and `quantize.py`; then `leakcheck.sh`.

View `stacked` (addendum, #551): the stacked arrangement, the QR above or below the rest and the length following the content, for the five styles (Kept style, Name first, Headline, Kind bar, Tower) on QL 62 and on 24 and 18 mm tape (thing, container, place; one scale of 5 px per mm; lengths measured from the drawn label), a sheet cell turned by 90 degrees, a cell where the turned direction is disabled, and the direction control on other media. Everything on it is Calculated and a proposal in the sense of spec section 16. [Screenshot](png/p5b-01-kept-label-layouts-stacked-1280-light.png).

**Dropped after the print (2026-12-25):** no Kept label prints along the 62 mm roll. The pictures of `kept_large`, over 16 cm of roll per label, stay as drawn and are not built; on QL 62 the direction Along is shown disabled with its reason on the P5b-2 to P5b-5 surfaces too.

## Part P5b-2 to P5b-5: Kept label styles (#551)

Mockups for the Kept label styles per medium, awaiting the maintainer's approval before any P5b UI code (spec `2026-12-16-p5b-kept-label-layouts-design.md` section 12). Six styles in every list: Kept style, Name first, Headline, Kind bar, Tower and Classic (the 1.8 label; migrated installs show it selected, with its content type and layout preset). Classic is not available on QL 29 and on P-touch 9, 6 and 3.5 mm tape; there it falls back to the Kept style with a note. Per page, `png/p5b-0N-overview-1280-light.png` shows every view side by side.

- P5b-2 [Settings › Kept › Label format](./p5b-02-kept-settings-style.html): style cards per kind, Classic's two selects, direction, preview for the active printer's medium. Views `migrated`, `kept`, `tower`, `tape`, `types`, `copies`, `german`.
- P5b-3 [Print dialog](./p5b-03-kept-print-dialog.html): style, resolved variant, direction note, the short-code QR note. Views `roll`, `classic`, `list`, `tape`, `copies`.
- P5b-4 [Inbox layout select](./p5b-04-kept-inbox-select.html): every direction state of spec 5.5 (Tower fixed, narrow tape, QL 29, turned cell, die-cut hidden) and the read-only "Previous layout" entry.
- P5b-5 [Rule editor](./p5b-05-kept-rule-editor.html): the six styles and the direction instead of the generic layouts; a migrated rule shows Classic with its stored values.

Classic and the turned sheet cell are **real renders from the hub** (`src/render_hub.py` runs `LayoutEngine.render` with `kept_label` and `render_kept_cell`; the PNGs are in `renders/`, embedded through `src/renders.json`); the other styles are drawings. Maintainer decisions of 2026-12-17: fresh installs default to the Kept style and migrated installs show Classic; Name first and Headline stay as two entries with the note; the rule editor only hints about the medium; the tab Label format sits between Connection and Label webhook.

Rebuild: `PYTHONPATH=. python ../docs/designs/1.9.0/src/render_hub.py` from `backend/` (hub virtualenv), then `node ../docs/designs/1.9.0/src/build.mjs p5b-0` and `shoot.mjs p5b-02 p5b-03 p5b-04 p5b-05` from `frontend/`, then `quantize.py`.
